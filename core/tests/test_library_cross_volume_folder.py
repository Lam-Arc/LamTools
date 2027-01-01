"""Cross-device moves must not erase files outside the completed copy."""

from __future__ import annotations

import errno
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from lamtools_core.library import file_ops


# user:“优化现有的，但是不加新功能”+(模拟跨盘复制和发布之间的变化，不操作真实用户文件。)
@pytest.fixture
def tree(tmp_path):
    source = tmp_path / "src" / "工作目录"
    target = tmp_path / "dst" / source.name
    (source / "nested").mkdir(parents=True)
    (source / "empty").mkdir()
    (source / "nested" / "note.md").write_bytes(b"old")
    return source, target


def _move(tree, monkeypatch, before_publish=None, after_publish=None):
    source, target = tree
    rename = file_ops._rename_without_replacing

    def cross_volume(src, dst):
        if src == source:
            raise OSError(errno.EXDEV, "simulated volume boundary")
        if before_publish:
            before_publish()
        rename(src, dst)
        if after_publish:
            after_publish()

    monkeypatch.setattr(file_ops, "_rename_without_replacing", cross_volume)
    result = file_ops.operate("move", paths=[str(source)], target_dir=str(target.parent))
    assert not list(target.parent.glob(".sunday-copy-*"))
    return result["items"][0]


def test_moves_complete_tree_and_empty_folder(tree, monkeypatch):
    source, target = tree
    assert _move(tree, monkeypatch)["status"] == "ok"
    assert not source.exists()
    assert (target / "nested" / "note.md").read_bytes() == b"old"
    assert (target / "empty").is_dir()


@pytest.mark.parametrize("overwrite", [False, True])
@pytest.mark.parametrize("edit", ["source", "target"])
def test_single_file_rewrite_at_publish_preserves_all_versions(tmp_path, monkeypatch, overwrite, edit):
    source = tmp_path / "src" / "item.bin"
    target = tmp_path / "dst" / source.name
    source.parent.mkdir()
    target.parent.mkdir()
    original = bytes(1024 * 1024) + b"old"
    updated = original[:-3] + b"new"
    source.write_bytes(original)
    if overwrite:
        target.write_bytes(b"previous")

    def update():
        changed = source if edit == "source" else target
        stamp = changed.stat()
        changed.write_bytes(updated)
        os.utime(changed, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))

    if overwrite:
        replace = file_ops.os.replace

        def cross_volume(src, dst):
            if src == source:
                raise OSError(errno.EXDEV, "simulated volume boundary")
            replace(src, dst)
            if src.name == "incoming":
                update()

        monkeypatch.setattr(file_ops.os, "replace", cross_volume)
        result = file_ops.operate("move", paths=[str(source)], target_dir=str(target.parent), conflict="overwrite")["items"][0]
    else:
        result = _move((source, target), monkeypatch, after_publish=update)

    assert result["status"] == "failed"
    assert source.read_bytes() == (updated if edit == "source" else original)
    if edit == "target":
        assert target.read_bytes() == updated
    else:
        assert target.read_bytes() == (b"previous" if overwrite else original)
    backups = list(target.parent.glob(".sunday-replace-*/previous"))
    if overwrite and edit == "target":
        assert len(backups) == 1
        assert backups[0].read_bytes() == b"previous"
        assert str(backups[0]) in result["message"]
    else:
        assert not backups


@pytest.mark.parametrize("change", ["added", "edited", "removed"])
def test_change_during_copy_preserves_source_without_publishing(tree, monkeypatch, change):
    source, target = tree
    note = source / "nested" / "note.md"
    copytree = file_ops.shutil.copytree

    def edit_after_copy(src, dst, *args, **kwargs):
        result = copytree(src, dst, *args, **kwargs)
        if src == source:
            if change == "added":
                (source / "nested" / "new.md").write_bytes(b"new")
            elif change == "edited":
                note.write_bytes(b"new")
                now = note.stat().st_mtime_ns + 2_000_000_000
                os.utime(note, ns=(now, now))
            else:
                note.unlink()
        return result

    monkeypatch.setattr(file_ops.shutil, "copytree", edit_after_copy)
    assert _move(tree, monkeypatch)["status"] == "failed"
    assert not target.exists()
    assert source.is_dir()
    if change == "added":
        assert (source / "nested" / "new.md").read_bytes() == b"new"
    elif change == "edited":
        assert note.read_bytes() == b"new"
    else:
        assert not note.exists()


@pytest.mark.parametrize("edit", ["source", "target"])
def test_same_length_rewrite_even_with_preserved_mtime_keeps_both(tree, monkeypatch, edit):
    source, target = tree
    note = Path("nested/note.md")

    def update():
        path = (source if edit == "source" else target) / note
        stamp = path.stat()
        path.write_bytes(b"new")
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))

    assert _move(tree, monkeypatch, after_publish=update)["status"] == "failed"
    assert (source / note).read_bytes() == (b"new" if edit == "source" else b"old")
    assert (target / note).read_bytes() == (b"new" if edit == "target" else b"old")


def test_new_file_after_publish_preserves_the_source_tree(tree, monkeypatch):
    source, target = tree
    new = source / "empty" / "new.txt"
    result = _move(tree, monkeypatch, after_publish=lambda: new.write_bytes(b"late"))
    assert result["status"] == "failed"
    assert new.read_bytes() == b"late"
    assert (source / "nested" / "note.md").read_bytes() == b"old"
    assert (target / "nested" / "note.md").read_bytes() == b"old"


def test_new_file_during_source_cleanup_is_not_removed(tree, monkeypatch):
    source, target = tree
    new = source / "nested" / "new.txt"
    unlink = Path.unlink

    def add_file(path, *args, **kwargs):
        if path == source / "nested" / "note.md":
            new.write_bytes(b"late")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", add_file)
    assert _move(tree, monkeypatch)["status"] == "failed"
    assert new.read_bytes() == b"late"
    assert (target / "nested" / "note.md").read_bytes() == b"old"


def test_locked_source_retains_the_published_copy(tree, monkeypatch):
    source, target = tree
    unlink = Path.unlink

    def locked(path, *args, **kwargs):
        if path == source / "nested" / "note.md":
            raise PermissionError("source locked")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", locked)
    result = _move(tree, monkeypatch)
    assert result["status"] == "failed"
    assert (source / "nested" / "note.md").read_bytes() == b"old"
    assert (target / "nested" / "note.md").read_bytes() == b"old"


def test_concurrent_destination_is_not_replaced(tree, monkeypatch):
    source, target = tree

    def occupy():
        target.mkdir()
        (target / "foreign").write_bytes(b"other")

    assert _move(tree, monkeypatch, before_publish=occupy)["status"] == "failed"
    assert (source / "nested" / "note.md").read_bytes() == b"old"
    assert (target / "foreign").read_bytes() == b"other"
    assert not (target / "nested").exists()


def test_directory_reparse_point_is_rejected_before_copy(tree, monkeypatch):
    source, target = tree
    lstat = Path.lstat

    def junction(path):
        if path == source / "nested":
            return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return lstat(path)

    monkeypatch.setattr(Path, "lstat", junction)
    result = _move(tree, monkeypatch)
    assert result["status"] == "failed"
    assert not target.exists()
    assert (source / "nested" / "note.md").read_bytes() == b"old"


def test_replaced_destination_folder_is_checked_before_removing_children(tree, monkeypatch):
    source, target = tree
    lstat = Path.lstat

    def junction(path):
        if path == target / "nested":
            return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return lstat(path)

    monkeypatch.setattr(Path, "lstat", junction)
    assert _move(tree, monkeypatch)["status"] == "failed"
    assert (source / "nested" / "note.md").read_bytes() == b"old"


def test_symlink_remains_a_link_without_removing_its_target(tree, monkeypatch):
    source, target = tree
    foreign = source.parent / "unrelated.txt"
    foreign.write_bytes(b"preserve")
    try:
        (source / "alias").symlink_to(foreign)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("Creating a symlink requires developer mode or permission")
        raise
    assert _move(tree, monkeypatch)["status"] == "ok"
    assert (target / "alias").is_symlink()
    assert (target / "alias").read_bytes() == foreign.read_bytes() == b"preserve"
    assert not source.exists()


@pytest.fixture
def simulated_links(tmp_path, monkeypatch):
    """Model links with tiny marker files so the race needs no link privileges."""
    lstat = Path.lstat
    is_symlink = Path.is_symlink
    readlink = os.readlink

    def marked(path):
        return path.is_relative_to(tmp_path) and path.is_file() and path.read_bytes().startswith(b"link:")

    def info(path):
        result = lstat(path)
        if not marked(path):
            return result
        return SimpleNamespace(
            st_mode=stat.S_IFLNK, st_dev=result.st_dev, st_ino=result.st_ino,
            st_mtime_ns=result.st_mtime_ns, st_size=result.st_size,
            st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT,
        )

    def create(path, target, target_is_directory=False):
        assert path.is_relative_to(tmp_path) and not target_is_directory
        with path.open("xb") as f:
            f.write(b"link:" + os.fsencode(target))

    def read(path, *args, **kwargs):
        if isinstance(path, Path) and marked(path):
            return os.fsdecode(path.read_bytes()[5:])
        return readlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "is_symlink", lambda path: marked(path) or is_symlink(path))
    monkeypatch.setattr(Path, "lstat", info)
    monkeypatch.setattr(Path, "symlink_to", create)
    monkeypatch.setattr(file_ops.os, "readlink", read)


@pytest.mark.parametrize("change", ["unchanged", "source", "target", "retarget"])
def test_standalone_link_requires_both_original_links_at_cleanup(tmp_path, simulated_links, monkeypatch, change):
    source, target = tmp_path / "alias", tmp_path / "dst" / "alias"
    source.write_bytes(b"link:one")

    def update():
        if change == "retarget":
            info = source.stat()
            source.write_bytes(b"link:two")
            os.utime(source, ns=(info.st_atime_ns, info.st_mtime_ns))
        elif change != "unchanged":
            (source if change == "source" else target).write_bytes(b"new file")

    result = _move((source, target), monkeypatch, after_publish=update)
    if change == "unchanged":
        assert result["status"] == "ok"
        assert not source.exists()
    else:
        assert result["status"] == "failed"
        expected = {"source": b"new file", "retarget": b"link:two", "target": b"link:one"}
        assert source.read_bytes() == expected[change]
    assert target.read_bytes() == (b"new file" if change == "target" else b"link:one")


@pytest.mark.parametrize("source_bytes,target_bytes", [(b"link:one", b"old"), (b"new", b"link:two")])
def test_standalone_link_overwrite_is_rejected(tmp_path, simulated_links, source_bytes, target_bytes):
    source, target = tmp_path / "alias", tmp_path / "dst" / "alias"
    source.write_bytes(source_bytes)
    target.parent.mkdir()
    target.write_bytes(target_bytes)
    result = file_ops.operate("move", paths=[str(source)], target_dir=str(target.parent), conflict="overwrite")
    assert result["items"][0]["status"] == "failed"
    assert source.read_bytes() == source_bytes
    assert target.read_bytes() == target_bytes
