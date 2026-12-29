import os
import struct
import time

import pytest

from lamtools_core.library.file_changes import ChangesLost, DirectoryChanges, _parents, _changes, Change


def record(name, action=1, next_offset=0):
    raw = name.encode("utf-16-le")
    return struct.pack("<III", next_offset, action, len(raw)) + raw


def test_native_record_validation(tmp_path):
    root = str(tmp_path)
    first = record(os.path.join("a", "one.txt"))
    size = (len(first) + 3) & ~3
    payload = record(os.path.join("a", "one.txt"), 4, size).ljust(size, b"\x00") + record(os.path.join("b", "new.txt"), 5)
    assert _changes(root,payload) == [
        Change(str(tmp_path / "a" / "one.txt"),4), Change(str(tmp_path / "b" / "new.txt"),5)]
    assert _parents(root, payload) == {str(tmp_path / "a"), str(tmp_path / "b")}
    (tmp_path / "a").mkdir()
    assert _parents(root, record("a", 3)) == {str(tmp_path / "a")}
    assert _parents(root, record("a", 1)) == {root}
    for damaged in (b"", b"short", record(os.path.join("..", "outside")), record("x", 9), record("x", 1, 2)):
        with pytest.raises(ChangesLost):
            _parents(root, damaged)


def collect(watch, expected):
    seen = set()
    end = time.monotonic() + 3
    while time.monotonic() < end:
        seen |= watch.drain()
        if expected <= seen:
            return seen
        time.sleep(.01)
    pytest.fail(f"Missing notifications: {expected-seen}")


@pytest.mark.skipif(os.name != "nt", reason="Windows native notification")
def test_windows_real_create_rename_delete_and_reopen(tmp_path):
    root = tmp_path / "scope"
    root.mkdir()
    a, b = root / "a", root / "b"
    a.mkdir(); b.mkdir()
    with DirectoryChanges(str(root)) as watch:
        file = a / "test.txt"
        file.write_text("new")
        collect(watch, {str(a)})
        target = b / "changed.txt"
        file.rename(target)
        collect(watch, {str(a), str(b)})
        target.unlink()
        collect(watch, {str(b)})
    assert not watch._file and not watch._event
    with DirectoryChanges(str(root)) as next_watch:
        (a / "reopen.txt").touch()
        collect(next_watch, {str(a)})


@pytest.mark.skipif(os.name != "nt", reason="Windows native notification")
def test_windows_replaced_scope_invalidated(tmp_path):
    root = tmp_path / "scope"
    root.mkdir()
    with DirectoryChanges(str(root)) as watch:
        root.rename(tmp_path / "old")
        root.mkdir()
        with pytest.raises(ChangesLost):
            watch.drain()

@pytest.mark.skipif(os.name != "nt", reason="Windows native notification")
def test_windows_real_overflow_is_detected(tmp_path):
    root = tmp_path / "scope"
    root.mkdir()
    with DirectoryChanges(str(root)) as watch:
        # More than 64 KiB of notification records without draining; no
        # requirement on exactly which record causes overflow.
        for i in range(500):
            (root / (f"{i:04d}-" + "x" * 120 + ".txt")).touch()
        with pytest.raises(ChangesLost):
            watch.drain()


@pytest.mark.skipif(os.name != "nt", reason="Windows native notification")
def test_real_events_keep_file_paths_and_actions(tmp_path):
    root = tmp_path / "scope"
    root.mkdir()
    old = root / "original name.txt"
    new = root / "renamed name.txt"
    old.touch()
    with DirectoryChanges(str(root)) as watch:
        old.rename(new)
        events = []
        end = time.monotonic() + 3
        while time.monotonic() < end:
            events.extend(watch.drain_events())
            if Change(str(old),4) in events and Change(str(new),5) in events:
                break
            time.sleep(.01)
        assert events.index(Change(str(old),4)) < events.index(Change(str(new),5))
        new.unlink()
        events = []
        end = time.monotonic() + 3
        while time.monotonic() < end:
            events.extend(watch.drain_events())
            if Change(str(new),2) in events:
                break
            time.sleep(.01)
        assert Change(str(new),2) in events
