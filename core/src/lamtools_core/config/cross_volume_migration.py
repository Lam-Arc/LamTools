"""Recoverable, non-deleting cross-volume project moves."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4


def directory_identity(path: Path) -> tuple[int, int] | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISDIR(info.st_mode) or _is_reparse(info) or not info.st_ino):
        raise RuntimeError(f"Cannot migrate without a stable ordinary directory: {path}")
    return info.st_dev, info.st_ino


def _is_reparse(info: os.stat_result) -> bool:
    return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _version(info: os.stat_result) -> tuple[int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _tree_hash(root: Path) -> str:
    if directory_identity(root) is None:
        raise RuntimeError(f"Project folder is missing: {root}")
    fingerprint = hashlib.sha256()

    def visit(directory: Path) -> None:
        before = directory.lstat()
        with os.scandir(directory) as raw:
            entries = sorted(raw, key=lambda item: item.name)
        for entry in entries:
            path = Path(entry.path)
            current = path.lstat()
            relative = path.relative_to(root).as_posix()
            if _is_reparse(current):
                raise RuntimeError(f"Cross-volume migration does not follow a link or junction: {relative}")
            if stat.S_ISDIR(current.st_mode):
                fingerprint.update(json.dumps(["dir", relative]).encode("utf-8") + b"\n")
                visit(path)
            elif stat.S_ISREG(current.st_mode):
                digest = hashlib.sha256()
                with path.open("rb") as handle:
                    if _version(os.fstat(handle.fileno())) != _version(current):
                        raise RuntimeError(f"Project file changed during migration: {relative}")
                    while block := handle.read(1024 * 1024):
                        digest.update(block)
                    if _version(os.fstat(handle.fileno())) != _version(current):
                        raise RuntimeError(f"Project file changed during migration: {relative}")
                fingerprint.update(json.dumps(["file", relative, digest.hexdigest()]).encode("utf-8") + b"\n")
            else:
                raise RuntimeError(f"Cross-volume migration supports ordinary files and folders only: {relative}")
        if _version(directory.lstat()) != _version(before):
            raise RuntimeError(f"Project tree changed during migration: {directory}")

    visit(root)
    return fingerprint.hexdigest()


def begin_cross_volume(source: Path, root: Path) -> dict[str, Any]:
    # Both directories are on the same volumes as their final rename targets.
    workspace = Path(tempfile.mkdtemp(prefix=".sunday-migrate-", dir=root))
    backup = source.parent / f".sunday-project-backup-{uuid4().hex}"
    return {"workspace": str(workspace), "backup": str(backup)}


def _paths(source: Path, target: Path, meta: dict[str, Any]) -> tuple[Path, Path]:
    workspace, backup = Path(meta["workspace"]), Path(meta["backup"])
    if (not workspace.is_absolute() or workspace.parent.resolve() != target.parent.resolve()
            or not workspace.name.startswith(".sunday-migrate-")
            or not backup.is_absolute() or backup.parent.resolve() != source.parent.resolve()
            or not backup.name.startswith(".sunday-project-backup-")):
        raise RuntimeError("Invalid project migration staging or backup paths")
    return workspace, backup


def _identity(raw: Any) -> tuple[int, int] | None:
    if isinstance(raw, list) and len(raw) == 2 and all(type(part) is int for part in raw):
        return raw[0], raw[1]
    return None


def cross_commit_ready(source: Path, target: Path, source_id: tuple[int, int], meta: dict[str, Any]) -> bool:
    _, backup = _paths(source, target, meta)
    expected_target_id = _identity(meta.get("target_identity"))
    return (expected_target_id is not None and directory_identity(source) is None
            and directory_identity(target) == expected_target_id
            and directory_identity(backup) == source_id)


def complete_cross_volume(
    source: Path, target: Path, source_id: tuple[int, int], meta: dict[str, Any],
    persist: Callable[[], None],
) -> None:
    work, backup = _paths(source, target, meta)
    source_state = directory_identity(source)
    backup_state = directory_identity(backup)
    stage = work / "incoming"
    staged_id = _identity(meta.get("target_identity"))
    digest = meta.get("digest")
    if directory_identity(target) is not None:
        if (not cross_commit_ready(source, target, source_id, meta)
                or _tree_hash(target) != digest or _tree_hash(backup) != digest):
            raise RuntimeError(f"An interrupted cross-volume move needs reconciliation: {target}")
        return
    if source_state == source_id and backup_state is None:
        if directory_identity(work) is None:
            raise RuntimeError(f"Migration staging directory disappeared: {work}")
        original = _tree_hash(source)
        if staged_id is None or directory_identity(stage) != staged_id or digest != original or _tree_hash(stage) != original:
            if os.path.lexists(stage):
                # Do not delete data even if it might be an interrupted copy.
                stage.rename(work / f"interrupted-{uuid4().hex}")
            shutil.copytree(source, stage, symlinks=True)
            verified = _tree_hash(stage)
            if original != verified or _tree_hash(source) != original:
                raise RuntimeError(f"Project changed while copying; original kept: {source}")
            staged_id = directory_identity(stage)
            if staged_id is None:
                raise RuntimeError("Verified project copy disappeared")
            digest = original
            meta.update(digest=digest, target_identity=list(staged_id))
            persist()  # Durable verification before renaming the source.
        if directory_identity(source) != source_id or os.path.lexists(backup):
            raise RuntimeError("Cross-volume source or backup name changed")
        source.rename(backup)
    elif source_state is not None or backup_state != source_id:
        raise RuntimeError(f"Cross-volume source layout changed: {source} / {backup}")

    if (staged_id is None or not isinstance(digest, str)
            or directory_identity(backup) != source_id
            or directory_identity(stage) != staged_id
            or _tree_hash(backup) != digest or _tree_hash(stage) != digest):
        # Where possible restore the original name rather than leaving an
        # uncommitted migration invisible. Keep all staged bytes for diagnosis.
        if directory_identity(backup) == source_id and not os.path.lexists(source):
            backup.rename(source)
        raise RuntimeError(f"Cross-volume project verification failed: {source} / {backup}")
    if os.path.lexists(target):
        raise RuntimeError(f"Cross-volume destination became occupied: {target}")
    stage.rename(target)
    if directory_identity(target) != staged_id:
        raise RuntimeError(f"Cross-volume destination identity changed: {target}")
    try:
        work.rmdir()  # Only succeeds if this run left no partial copy.
    except OSError:
        pass


def retained_backup(meta: dict[str, Any]) -> str:
    return str(meta.get("backup") or "")
