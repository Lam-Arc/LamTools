from __future__ import annotations

import errno
from pathlib import Path

import pytest

from lamtools_core.library import file_ops


@pytest.fixture
def pair(tmp_path):
    source = tmp_path / "source" / "item.txt"
    target = tmp_path / "target" / source.name
    source.parent.mkdir()
    target.parent.mkdir()
    source.write_bytes(b"incoming")
    target.write_bytes(b"original")
    return source, target


def _run(action, source, target, conflict="overwrite"):
    return file_ops.operate(
        action, paths=[str(source)], target_dir=str(target.parent),
        new_name=target.name, conflict=conflict,
    )["items"][0]


def _cross_volume(monkeypatch, source, target, *, fail_restore=False):
    replace = file_ops.os.replace

    def inject(old, new):
        if (Path(old), Path(new)) == (source, target):
            raise OSError(errno.EXDEV, "simulated volume boundary")
        if fail_restore and Path(old).name == "previous" and Path(new) == target:
            raise OSError(errno.EACCES, "simulated restore lock")
        return replace(old, new)

    monkeypatch.setattr(file_ops.os, "replace", inject)


def _lock_source(monkeypatch, source):
    unlink = Path.unlink

    def inject(self, *args, **kwargs):
        if self == source:
            raise PermissionError("simulated source lock")
        return unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", inject)


def test_copy_overwrite_preserves_old_target_when_copy_is_interrupted(pair, monkeypatch):
    source, target = pair

    def interrupted_copy(origin, stage):
        Path(stage).write_bytes(b"partial")
        raise OSError("simulated interrupted write")

    monkeypatch.setattr(file_ops.shutil, "copy2", interrupted_copy)

    assert _run("copy", source, target)["status"] == "failed"
    assert target.read_bytes() == b"original"
    assert source.read_bytes() == b"incoming"
    assert list(target.parent.iterdir()) == [target]


@pytest.mark.parametrize("action", ["copy", "move", "rename"])
def test_overwrite_with_locked_destination_preserves_both_files(pair, monkeypatch, action):
    source, target = pair
    if action == "rename":
        target = source.with_name("other.txt")
        target.write_bytes(b"original")
    replace = file_ops.os.replace

    def locked(origin, destination):
        if Path(destination) == target:
            raise PermissionError("simulated destination lock")
        return replace(origin, destination)

    monkeypatch.setattr(file_ops.os, "replace", locked)

    assert _run(action, source, target)["status"] == "failed"
    assert target.read_bytes() == b"original"
    assert source.read_bytes() == b"incoming"


@pytest.mark.parametrize("action", ["copy", "move", "rename"])
def test_explicit_regular_overwrite_publishes_complete_file(pair, action):
    source, target = pair
    if action == "rename":
        target = source.with_name("other.txt")
        target.write_bytes(b"original")

    result = _run(action, source, target)
    assert result["status"] == "ok"
    assert result["decision"] == "overwrite"
    assert target.read_bytes() == b"incoming"
    assert source.exists() == (action == "copy")


@pytest.mark.parametrize("action", ["copy", "move", "rename"])
@pytest.mark.parametrize("side", ["source", "target", "both"])
def test_directory_conflict_never_removes_contents(pair, action, side):
    source, target = pair
    if action == "rename":
        target = source.with_name("other.txt")
        target.write_bytes(b"original")
    for path, contents in ((source, b"incoming"), (target, b"original")):
        if side == "both" or (path == source and side == "source") or (path == target and side == "target"):
            path.unlink()
            path.mkdir()
            (path / "kept.txt").write_bytes(contents)

    assert _run(action, source, target)["status"] == "failed"
    assert (source / "kept.txt" if source.is_dir() else source).read_bytes() == b"incoming"
    assert (target / "kept.txt" if target.is_dir() else target).read_bytes() == b"original"


def test_cross_volume_overwrite_replaces_completely(pair, monkeypatch):
    source, target = pair
    _cross_volume(monkeypatch, source, target)

    assert _run("move", source, target)["status"] == "ok"
    assert target.read_bytes() == b"incoming"
    assert not source.exists()
    assert list(target.parent.iterdir()) == [target]


def test_cross_volume_overwrite_restores_old_file_when_source_cannot_be_removed(pair, monkeypatch):
    source, target = pair
    _cross_volume(monkeypatch, source, target)
    _lock_source(monkeypatch, source)

    assert _run("move", source, target)["status"] == "failed"
    assert source.read_bytes() == b"incoming"
    assert target.read_bytes() == b"original"
    assert list(target.parent.iterdir()) == [target]


def test_cross_volume_overwrite_returns_a_recovery_path_if_restore_is_locked(pair, monkeypatch):
    source, target = pair
    _cross_volume(monkeypatch, source, target, fail_restore=True)
    _lock_source(monkeypatch, source)

    result = _run("move", source, target)
    assert result["status"] == "failed"
    saved = list(target.parent.glob(".sunday-replace-*/previous"))
    assert len(saved) == 1
    assert str(saved[0]) in result["message"]
    assert saved[0].read_bytes() == b"original"
    assert source.read_bytes() == b"incoming"


def test_noncolliding_directory_copy_and_move_are_unchanged(tmp_path):
    origin = tmp_path / "source" / "folder"
    copied = tmp_path / "copy" / origin.name
    moved = tmp_path / "move" / origin.name
    origin.mkdir(parents=True)
    (origin / "item").write_bytes(b"kept")

    assert _run("copy", origin, copied)["status"] == "ok"
    assert _run("move", origin, moved)["status"] == "ok"
    assert not origin.exists()
    assert (copied / "item").read_bytes() == (moved / "item").read_bytes() == b"kept"


def test_skip_and_choose_a_new_name_leave_original_intact(pair):
    source, target = pair
    assert _run("copy", source, target, "skip")["status"] == "skipped"
    copied = _run("copy", source, target, "rename")
    assert copied["decision"] == "renamed"
    assert Path(copied["target"]).read_bytes() == b"incoming"
    assert target.read_bytes() == b"original"


def test_overwrite_of_same_physical_file_is_a_noop(pair):
    source, target = pair
    target.unlink()
    target.hardlink_to(source)
    assert _run("copy", source, target)["status"] == "skipped"
    assert source.read_bytes() == target.read_bytes() == b"incoming"
