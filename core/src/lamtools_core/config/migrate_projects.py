"""Migrate existing project workspaces into the default lam_projects/ directory.

Each historical ``core_projects`` row is moved to ``lam_projects/<name>/`` and the
database references (project row, session snapshots, arrange jobs) are rewritten to
point at the new ``work_root``.

Safety rules (the migration never destroys the repo or unrelated data):

* If the source ``work_root`` is the repository root or its ``core/`` directory, the
  folder is left in place — only the DB row is updated to a fresh path under
  ``lam_projects/``.
* If the source ``work_root`` no longer exists *and* lives under the system temp
  directory, the project row (and its sessions) are deleted as stale residue.
* An ordinary workspace on the same volume is renamed with a durable journal.
  Across volumes, a verified copy is promoted while the original remains
  recoverable on its original volume.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from sqlalchemy import select, update

from lamtools_core.runtime.single_instance import SchedulerLease

from .cross_volume_migration import (
    begin_cross_volume, complete_cross_volume, cross_commit_ready,
    directory_identity as _directory_identity, retained_backup,
)
from .root import atomic_write_text, default_projects_root


@dataclass(frozen=True)
class MigrationAction:
    """The planned/applied outcome for a single project row."""

    project_id: str
    name: str
    action: str  # "moved" | "skipped" | "deleted" | "unchanged"
    old_work_root: str
    new_work_root: str = ""
    reason: str = ""


@dataclass
class MigrationReport:
    actions: list[MigrationAction] = field(default_factory=list)
    applied: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "applied": self.applied,
            "actions": [a.__dict__ for a in self.actions],
        }


def _repo_root() -> Path:
    # config/migrate_projects.py → config → src/lamtools_core → core → repo root
    return Path(__file__).resolve().parents[4]


def _is_protected_path(work_root: Path) -> bool:
    """True for the repository root or its core/ directory (never move these)."""
    repo = _repo_root()
    try:
        resolved = work_root.resolve()
    except OSError:
        return False
    return resolved == repo or resolved == (repo / "core")


def _is_temp_residue(work_root: Path) -> bool:
    """True when a missing work_root lives under the system temp directory."""
    if work_root.exists():
        return False
    try:
        temp_base = Path(tempfile.gettempdir()).resolve()
        resolved = work_root.resolve()
    except OSError:
        return False
    try:
        resolved.relative_to(temp_base)
    except ValueError:
        return False
    return True


def _unique_target(base: Path, name: str, taken: set[str]) -> Path:
    """Return a non-conflicting target directory under ``base`` for ``name``."""
    # A display label is not a filesystem path.
    name = "".join(ch if ch.isalnum() or ch in " -_." else "_" for ch in name).strip(" .") or "project"
    candidate = base / name
    suffix = 2
    while os.path.normcase(str(candidate)) in taken or os.path.lexists(candidate):
        candidate = base / f"{name}_{suffix}"
        suffix += 1
    taken.add(os.path.normcase(str(candidate)))
    return candidate


def _nested_project_paths(paths: set[Path]) -> set[Path]:
    """Find both ends of every nested pair of resolved project paths."""
    nested: set[Path] = set()
    for path in paths:
        for parent in path.parents:
            if parent in paths:
                nested.update((path, parent))
    return nested


async def plan_project_migration(session: Any) -> list[MigrationAction]:
    """Compute the planned actions for every project row without touching the DB."""
    from lamtools_core.app.core_db import CoreProject

    rows = (
        await session.execute(select(CoreProject).order_by(CoreProject.created_at.asc()))
    ).scalars().all()

    target_root = default_projects_root().resolve()
    occurrences = Counter(Path(row.work_root).resolve() for row in rows)
    nested = _nested_project_paths(set(occurrences))
    # A registered project can be temporarily offline. Reserve its top-level
    # folder even when there is no directory entry to catch the collision.
    taken: set[str] = set()
    for path in occurrences:
        if path != target_root and path.is_relative_to(target_root):
            first = path.relative_to(target_root).parts[0]
            taken.add(os.path.normcase(str(target_root / first)))
    actions: list[MigrationAction] = []
    for row in rows:
        old = Path(row.work_root)
        resolved = old.resolve()
        # user:“优化现有的，但是不加新功能”“不要改别人要实现的功能”+(重叠项目保留原路径和会话，避免移动父目录后误删子项目)。
        if resolved in nested:
            actions.append(MigrationAction(row.id, row.name, "unchanged", str(old), str(old), "nested project folders; automatic migration refused"))
            continue
        if resolved.is_relative_to(target_root):
            actions.append(MigrationAction(row.id, row.name, "unchanged", str(old), str(old), "already in projects root"))
            continue
        if not _is_protected_path(old) and target_root.is_relative_to(resolved):
            actions.append(MigrationAction(row.id, row.name, "unchanged", str(old), str(old), "cannot move a parent of the projects root"))
            continue
        if occurrences[resolved] > 1:
            actions.append(MigrationAction(row.id, row.name, "unchanged", str(old), str(old), "shared project folder; automatic migration refused"))
            continue
        if _is_protected_path(old):
            target = _unique_target(target_root, row.name or old.name, taken)
            actions.append(MigrationAction(
                project_id=row.id,
                name=row.name,
                action="skipped",
                old_work_root=str(old),
                new_work_root=str(target),
                reason="protected repo path; folder left in place, DB path updated",
            ))
        elif _is_temp_residue(old):
            actions.append(MigrationAction(
                project_id=row.id,
                name=row.name,
                action="deleted",
                old_work_root=str(old),
                reason="stale temp residue; directory missing",
            ))
        elif not old.exists():
            target = _unique_target(target_root, row.name or old.name, taken)
            actions.append(MigrationAction(
                project_id=row.id,
                name=row.name,
                action="skipped",
                old_work_root=str(old),
                new_work_root=str(target),
                reason="source directory missing; DB path updated",
            ))
        else:
            target = _unique_target(target_root, row.name or old.name, taken)
            actions.append(MigrationAction(
                project_id=row.id,
                name=row.name,
                action="moved",
                old_work_root=str(old),
                new_work_root=str(target),
            ))
    return actions


def _validate_destination(target: Path, root: Path) -> None:
    if not target.is_absolute() or target.parent.resolve() != root or target.name in {"", ".", ".."}:
        raise RuntimeError(f"Migration destination is outside its configured root: {target}")


def _write_move(journal: Path, root: Path, action: MigrationAction, move: dict[str, Any]) -> None:
    atomic_write_text(journal, json.dumps({
        "version": 2, "root": str(root), "action": action.__dict__, "move": move,
    }, ensure_ascii=False))


def _record_move(journal: Path, action: MigrationAction, root: Path) -> dict[str, Any]:
    old, new = Path(action.old_work_root), Path(action.new_work_root)
    _validate_destination(new, root)
    if not old.is_absolute() or _is_protected_path(old) or root.is_relative_to(old.resolve()):
        raise RuntimeError(f"Cannot move a relative or protected project path: {old}")
    identity = _directory_identity(old)
    if identity is None or os.path.lexists(new):
        raise RuntimeError(f"Workspace path changed since planning: {old} -> {new}")
    cross = begin_cross_volume(old, root) if identity[0] != root.stat().st_dev else None
    move = {"identity": list(identity), "cross": cross}
    _write_move(journal, root, action, move)
    return move


def _finish_folder_move(action: MigrationAction, identity: tuple[int, int]) -> None:
    old, new = Path(action.old_work_root), Path(action.new_work_root)
    existing_old, existing_new = _directory_identity(old), _directory_identity(new)
    if existing_old is None and existing_new == identity:
        return  # The same directory already moved before the database commit.
    if existing_old != identity or existing_new is not None:
        raise RuntimeError(f"Migration interrupted; workspace changed: {old} -> {new}")
    old.rename(new)  # Atomic and non-replacing on Windows. Never copy/delete a workspace.
    if _directory_identity(new) != identity:
        raise RuntimeError(f"Workspace identity changed after migration: {new}")


async def _rewrite_db_references(session: Any, old_root: str, new_root: str) -> None:
    """Update work_root in session snapshots and arrange jobs after a move."""
    from sqlalchemy.orm.attributes import flag_modified

    from lamtools_core.app.core_db import CoreArrangeJob, CoreThreadSnapshot

    await session.execute(
        update(CoreArrangeJob)
        .where(CoreArrangeJob.work_root == old_root)
        .values(work_root=new_root)
    )
    # Session snapshots store work_root inside a JSON blob; filter in Python so the
    # migration is portable across SQLite JSON path support levels.
    rows = (
        await session.execute(select(CoreThreadSnapshot))
    ).scalars().all()
    for snap in rows:
        state = dict(snap.snapshot_json or {})
        sess_state = state.get("session") if isinstance(state.get("session"), dict) else None
        if not sess_state:
            continue
        metadata = sess_state.get("metadata") if isinstance(sess_state.get("metadata"), dict) else {}
        if metadata.get("work_root") != old_root:
            continue
        metadata["work_root"] = new_root
        sess_state["metadata"] = metadata
        state["session"] = sess_state
        snap.snapshot_json = state
        flag_modified(snap, "snapshot_json")


async def _apply_action(
    session: Any, action: MigrationAction, root: Path, journal: Path,
    *, recovery: dict[str, Any] | None = None,
) -> MigrationAction:
    from lamtools_core.app.core_db import CoreProject, CoreThreadSnapshot
    from lamtools_core.app.core_session_store import delete_session_records, session_record_from_snapshot

    if action.action == "unchanged":
        return action
    project = await session.get(CoreProject, action.project_id, populate_existing=True)
    if project is None:
        raise RuntimeError(f"Project disappeared since planning: {action.project_id}")
    # user:“优化现有的，但是不加新功能”“不要改别人要实现的功能”+(执行或恢复前复查重叠，防止计划后新增项目导致目录和会话失联)。
    old = Path(action.old_work_root).resolve()
    protected = [old]
    if action.new_work_root:
        protected.append(Path(action.new_work_root).resolve())
    others = (await session.execute(select(CoreProject.id, CoreProject.work_root))).all()
    for other_id, other_root in others:
        if other_id == action.project_id:
            continue
        other = Path(other_root).resolve()
        if any(path.is_relative_to(other) or other.is_relative_to(path) for path in protected):
            if recovery is not None:
                raise RuntimeError("Project migration journal overlaps another project; manual reconciliation required")
            return replace(action, action="unchanged", new_work_root=action.old_work_root,
                           reason="nested project folders; automatic migration refused")
    if recovery is not None and project.work_root == action.new_work_root:
        identity = tuple(recovery["identity"])
        cross = recovery.get("cross")
        source, target = Path(action.old_work_root), Path(action.new_work_root)
        committed = (
            cross_commit_ready(source, target, identity, cross) if cross is not None
            else _directory_identity(source) is None and _directory_identity(target) == identity
        )
        if not committed:
            raise RuntimeError("Committed project migration requires manual reconciliation")
        journal.unlink(missing_ok=True)
        return replace(action, reason=f"source backup retained: {retained_backup(cross)}") if cross is not None else action
    if project.work_root != action.old_work_root:
        raise RuntimeError(f"Project path changed since planning: {action.project_id}")
    if action.action == "deleted":
        if not _is_temp_residue(Path(project.work_root)):
            raise RuntimeError("Temp project directory changed since planning")
        rows = (await session.execute(select(CoreThreadSnapshot))).scalars().all()
        sessions = [session_record_from_snapshot(row) for row in rows]
        await delete_session_records(session, [s.id for s in sessions if s.metadata.get("work_root") == project.work_root])
        await session.delete(project)
        await session.commit()
        return action

    target = Path(action.new_work_root)
    _validate_destination(target, root)
    cross = None
    if action.action == "moved":
        move = recovery if recovery is not None else _record_move(journal, action, root)
        identity = tuple(move["identity"])
        cross = move.get("cross")
        if cross is None:
            _finish_folder_move(action, identity)
        else:
            complete_cross_volume(
                Path(action.old_work_root), target, identity, cross,
                lambda: _write_move(journal, root, action, move),
            )
    elif action.action != "skipped":
        raise RuntimeError(f"Unsupported project migration action: {action.action}")
    changed = await session.execute(
        update(CoreProject)
        .where(CoreProject.id == action.project_id, CoreProject.work_root == action.old_work_root)
        .values(work_root=action.new_work_root)
    )
    if changed.rowcount != 1:
        raise RuntimeError(f"Project changed during migration: {action.project_id}")
    await _rewrite_db_references(session, action.old_work_root, action.new_work_root)
    await session.commit()
    if action.action == "moved":
        journal.unlink(missing_ok=True)
    return replace(action, reason=f"source backup retained: {retained_backup(cross)}") if cross is not None else action


def _read_move(journal: Path, root: Path) -> tuple[MigrationAction, dict[str, Any]]:
    with journal.open("r", encoding="utf-8") as handle:
        raw = json.loads(handle.read(64 * 1024))
    if raw.get("version") != 2 or raw.get("root") != str(root):
        raise RuntimeError("Existing project migration has a different root or journal version")
    action = MigrationAction(**raw["action"])
    move = raw["move"]
    identity = move["identity"]
    if move.get("cross") is not None and not isinstance(move["cross"], dict):
        raise RuntimeError("Invalid project migration cross-volume journal")
    if action.action != "moved" or len(identity) != 2 or any(type(part) is not int for part in identity):
        raise RuntimeError("Invalid project migration journal")
    old = Path(action.old_work_root)
    if _is_protected_path(old) or root.is_relative_to(old.resolve()):
        raise RuntimeError("Journal proposes to move a protected project parent")
    _validate_destination(Path(action.new_work_root), root)
    return action, move


async def migrate_projects(db: Any, *, apply: bool = False) -> MigrationReport:
    """Apply one recoverable workspace move at a time; dry run does not write."""
    root = default_projects_root().resolve()
    path = Path(db.path).resolve()
    journal = path.with_name(f".{path.name}.project-migration.json")
    if not apply:
        async with db.session_factory() as session:
            if os.path.lexists(journal):
                action, _ = _read_move(journal, root)
                return MigrationReport(actions=[action], applied=False)
            return MigrationReport(actions=await plan_project_migration(session), applied=False)

    lease = SchedulerLease(path.with_name(f".{path.name}.project-migration.lock"))
    if not lease.acquire():
        raise RuntimeError("A project migration is already running or cannot acquire its lease")
    try:
        root.mkdir(parents=True, exist_ok=True)
        applied: list[MigrationAction] = []
        if os.path.lexists(journal):
            action, move = _read_move(journal, root)
            async with db.session_factory() as session:
                applied.append(await _apply_action(session, action, root, journal, recovery=move))
        async with db.session_factory() as session:
            actions = await plan_project_migration(session)
        recovered = {action.project_id for action in applied}
        for action in actions:
            if action.project_id in recovered:
                continue
            async with db.session_factory() as session:
                applied.append(await _apply_action(session, action, root, journal))
        return MigrationReport(actions=applied, applied=True)
    finally:
        lease.release()
