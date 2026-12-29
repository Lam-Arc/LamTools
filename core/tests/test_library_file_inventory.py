import os
import threading
from pathlib import Path

import pytest

from lamtools_core.library import local_search
from lamtools_core.library.everything import EverythingError, SearchSpec
from lamtools_core.library.file_inventory import FileInventory


@pytest.fixture
def fixture(tmp_path):
    root = tmp_path / "scope"
    root.mkdir()
    for folder in ("a", "b", "中文"):
        sub = root / folder
        sub.mkdir()
        for i, name in enumerate(("报告.PDF", "Café.txt", "report 1.md", "REPORT 2.txt", "photo.png")):
            (sub / name).write_bytes(b"x" * (i + 1))
    index = FileInventory(tmp_path / "inventory.db")
    return root, index


@pytest.mark.parametrize("filters", [
    {}, {"query": "报告"}, {"query": "CAFÉ"}, {"query": "REPORT", "case_sensitive": True},
    {"query": '"report 1"'}, {"query": "*.txt"}, {"query": "report ext:txt size:>2"},
    {"query": "中文", "match_path": True}, {"kinds": ["folder"]},
    {"extensions": ["md", "txt"], "size_max": 3},
    {"kinds": ["document"], "created_within_days": 1, "modified_within_days": 1},
    {"query": "missing"},
])
def test_selection_filter_sort_and_paging(fixture, filters):
    root, index = fixture
    state = index.refresh(str(root), threading.Event())
    assert state.complete and state.count == 18
    for sort in ("name", "path", "size", "date_created", "date_modified"):
        for descending in (False, True):
            spec = SearchSpec(scope=str(root), limit=3, sort=sort, descending=descending, **filters)
            direct = local_search.scan(spec, threading.Event()).hits
            items = []
            for offset in range(0, max(1, len(direct)), 3):
                spec.offset = offset
                result = index.search(spec)
                assert result.coverage == state
                assert result.snapshot_total == len(direct)
                items.extend(result.items)
            assert items == direct


def test_restart_create_delete_rename(fixture):
    root, index = fixture
    initial = index.refresh(str(root), threading.Event())
    (root / "a" / "报告.PDF").rename(root / "a" / "renamed.pdf")
    (root / "b" / "报告.PDF").unlink()
    (root / "b" / "new.pdf").write_bytes(b"new")
    # A persisted snapshot is explicitly historical until refreshed.
    reopened = FileInventory(index.path)
    old = reopened.search(SearchSpec(scope=str(root), query="报告"))
    assert old.coverage == initial and old.snapshot_total == 3
    current = reopened.refresh(str(root), threading.Event())
    assert current.complete and current.count == initial.count
    items = reopened.search(SearchSpec(scope=str(root), extensions=["pdf"])).items
    assert {h.name for h in items} == {"报告.PDF", "renamed.pdf", "new.pdf"}


def test_cancel_rollback_and_bounded_incomplete(fixture):
    root, index = fixture
    old = index.refresh(str(root), threading.Event())
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(EverythingError, match="索引已停止"):
        index.refresh(str(root), cancel)
    assert index.search(SearchSpec(scope=str(root))).coverage == old
    partial = index.refresh(str(root), threading.Event(), max_entries=1)
    assert not partial.complete and partial.count == 1
    assert index.search(SearchSpec(scope=str(root))).coverage == partial
    assert index.refresh(str(root), threading.Event()).complete


def test_unknown_scope_and_unsafe_expression(fixture, tmp_path):
    root, index = fixture
    assert index.search(SearchSpec(scope=str(root))).coverage is None
    index.refresh(str(root), threading.Event())
    assert index.search(SearchSpec(scope=str(tmp_path))).coverage is None
    for spec in [SearchSpec(scope=str(root), regex=True), SearchSpec(scope=str(root), query="a|b")]:
        with pytest.raises(EverythingError) as err:
            index.search(spec)
        assert err.value.code == "unsupported_expression"
    with pytest.raises(ValueError):
        index.refresh("", threading.Event())


def test_reader_sees_committed_generation_during_cancelled_refresh(fixture, monkeypatch):
    root, index = fixture
    prior = index.refresh(str(root), threading.Event())
    (root / "new.txt").touch()
    real_scandir = os.scandir
    started, release, cancel = threading.Event(), threading.Event(), threading.Event()
    errors = []
    def paused(folder):
        if Path(folder) == root:
            started.set()
            assert release.wait(5)
        return real_scandir(folder)
    monkeypatch.setattr(os, "scandir", paused)
    def refresh():
        try:
            index.refresh(str(root), cancel)
        except EverythingError as exc:
            errors.append(exc.code)
    thread = threading.Thread(target=refresh)
    thread.start()
    try:
        assert started.wait(5)
        snap = index.search(SearchSpec(scope=str(root)))
        assert snap.coverage == prior and snap.snapshot_total == prior.count
        cancel.set()
    finally:
        release.set()
        thread.join(5)
    assert not thread.is_alive() and errors == ["cancelled"]
    assert index.search(SearchSpec(scope=str(root))).coverage == prior


def test_scoped_separation_and_unreadable_root(fixture, tmp_path):
    root, index = fixture
    other = tmp_path / "other"
    other.mkdir()
    (other / "outside.txt").touch()
    index.refresh(str(other), threading.Event())
    index.refresh(str(root), threading.Event())
    assert index.search(SearchSpec(scope=str(other))).snapshot_total == 1
    assert index.search(SearchSpec(scope=str(root), query="outside")).snapshot_total == 0
    with pytest.raises(OSError):
        index.refresh(str(tmp_path / "missing"), threading.Event())
    assert index.search(SearchSpec(scope=str(root))).snapshot_total == 18


def test_inventory_exceeds_fallback_result_cap(tmp_path):
    root = tmp_path / "many"
    root.mkdir()
    for n in range(2501):
        (root / f"entry-{n:04}.txt").touch()
    index = FileInventory(tmp_path / "metadata.db")
    coverage = index.refresh(str(root), threading.Event())
    assert coverage.complete and coverage.count == 2501
    last = index.search(SearchSpec(scope=str(root), query="entry", offset=2500, limit=60))
    assert last.snapshot_total == 2501
    assert [hit.name for hit in last.items] == ["entry-2500.txt"]
    assert not local_search.scan(SearchSpec(scope=str(root)), threading.Event()).exact


def test_search_order_matches_existing_for_nested_punctuation(tmp_path):
    root = tmp_path / "scope"
    root.mkdir()
    for child in ("a", "a["):
        (root / child).mkdir()
        (root / child / "same.txt").touch()
    index = FileInventory(tmp_path / "metadata.db")
    index.refresh(str(root), threading.Event())
    args = SearchSpec(scope=str(root), query="same.txt")
    assert index.search(args).items == local_search.scan(args, threading.Event()).hits
def test_incremental_cross_folder_changes(fixture, monkeypatch):
    root, index = fixture
    previous = index.refresh(str(root), threading.Event())
    (root / "a" / "report 1.md").rename(root / "b" / "moved.md")
    (root / "b" / "photo.png").unlink()
    (root / "a" / "new.txt").write_bytes(b"new content")
    real = os.scandir
    scanned = []
    def observe(folder):
        scanned.append(Path(folder))
        return real(folder)
    monkeypatch.setattr(os, "scandir", observe)
    result = index.reconcile(str(root), [str(root / "a"), str(root / "b")], threading.Event())
    assert result.complete and result.count == previous.count
    assert set(scanned) == {root / "a", root / "b"}
    spec = SearchSpec(scope=str(root), limit=60)
    assert index.search(spec).items == local_search.scan(spec, threading.Event()).hits
    assert FileInventory(index.path).search(spec).items == index.search(spec).items


def test_incremental_rollback_and_generation(fixture):
    root, index = fixture
    old = index.refresh(str(root), threading.Event())
    (root / "a" / "new.txt").touch()
    spec = SearchSpec(scope=str(root))
    with pytest.raises(EverythingError):
        index.reconcile(str(root), [str(root / "a")], threading.Event(), max_entries=1)
    assert index.search(spec).coverage == old
    new = index.reconcile(str(root), [str(root / "a")], threading.Event())
    assert new.count == old.count + 1
    with pytest.raises(EverythingError) as exc:
        index.search(spec, expected_scanned_at=old.scanned_at)
    assert exc.value.code == "snapshot_changed"
    assert index.search(spec, expected_scanned_at=new.scanned_at).coverage == new


def test_incremental_requires_complete_baseline_and_inside_scope(fixture):
    root, index = fixture
    with pytest.raises(EverythingError):
        index.reconcile(str(root), [str(root / "a")], threading.Event())
    index.refresh(str(root), threading.Event())
    with pytest.raises(ValueError):
        index.reconcile(str(root), [str(root.parent)], threading.Event())
    # A missing dirty folder requires the caller to promote its parent.
    with pytest.raises(OSError):
        index.reconcile(str(root), [str(root / "missing")], threading.Event())
    assert index.search(SearchSpec(scope=str(root))).snapshot_total == 18

def test_incremental_prefix_and_full_recovery(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    for name in ("a", "a-extra"):
        (root / name).mkdir()
        (root / name / "old.txt").touch()
    inventory = FileInventory(tmp_path / "index.db")
    old = inventory.refresh(str(root), threading.Event())
    (root / "a" / "old.txt").unlink()
    (root / "a-extra" / "unobserved.txt").touch()
    updated = inventory.reconcile(str(root), [str(root / "a")], threading.Event())
    spec = SearchSpec(scope=str(root), limit=60)
    assert {h.name for h in inventory.search(spec).items} == {"a", "a-extra", "old.txt"}
    with pytest.raises(EverythingError):
        inventory.reconcile(str(root), [str(root)], threading.Event(), max_entries=1)
    assert inventory.search(spec).coverage == updated
    # On restart/notification loss the caller must rebuild the complete scope.
    reopened = FileInventory(inventory.path)
    recovered = reopened.refresh(str(root), threading.Event())
    assert recovered.count == old.count
    assert reopened.search(spec).items == local_search.scan(spec, threading.Event()).hits


def test_cache_eviction_and_growth_limit_are_transactional(tmp_path):
    import sqlite3
    index = FileInventory(tmp_path / "bounded.db", retained_scopes=2)
    first, second, third = [tmp_path / name for name in ("first", "second", "third")]
    for root in (first, second, third):
        root.mkdir()
        (root / "one.txt").touch()
        (root / "child").mkdir()
    old = index.refresh(str(first), threading.Event(), max_entries=3)
    index.refresh(str(second), threading.Event(), max_entries=3)
    cancelled = threading.Event(); cancelled.set()
    with pytest.raises(EverythingError):
        index.refresh(str(third), cancelled, max_entries=3)
    assert index.search(SearchSpec(scope=str(first))).coverage == old
    # A complete 2-entry baseline can exceed the total row budget through
    # changes even if a single reconciliation itself fits the work budget.
    (first / "child" / "two.txt").touch()
    (first / "child" / "three.txt").touch()
    with pytest.raises(EverythingError) as exc:
        index.reconcile(str(first), [str(first / "child")], threading.Event(), max_entries=3)
    assert exc.value.code == "refresh_required"
    assert index.search(SearchSpec(scope=str(first))).coverage == old
    index.refresh(str(third), threading.Event(), max_entries=3)
    with sqlite3.connect(index.path) as db:
        assert db.execute("SELECT sum(count) FROM coverage").fetchone()[0] == 4
        assert db.execute("SELECT count(*) FROM files").fetchone()[0] == 4
    assert index.search(SearchSpec(scope=str(first))).coverage is None


def test_unfiltered_browse_reuses_transactional_coverage_count(fixture, monkeypatch):
    from contextlib import contextmanager

    root, index = fixture
    coverage = index.refresh(str(root), threading.Event())
    connect = index._connect
    statements = []

    @contextmanager
    def tracing():
        with connect() as db:
            db.set_trace_callback(statements.append)
            yield db

    monkeypatch.setattr(index, "_connect", tracing)
    for offset in (0, 3, 18):
        page = index.search(SearchSpec(scope=str(root), limit=3, offset=offset))
        assert page.snapshot_total == coverage.count
        assert len(page.items) == (3 if offset < coverage.count else 0)
    assert not any("count(*)" in sql.lower() for sql in statements)
    statements.clear()
    page = index.search(SearchSpec(scope=str(root), query="report", limit=3))
    assert page.snapshot_total == 6
    assert any("count(*)" in sql.lower() for sql in statements)
