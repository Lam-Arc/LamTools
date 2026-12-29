"""Durable metadata snapshots for explicitly selected Library directories.

No file contents, background disk discovery, or asset mutations. Readers see
one committed generation. Until live change tracking is connected every
snapshot is historical, never proof of the current filesystem state.
"""
from __future__ import annotations

from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import threading
import time

from .everything import EverythingError, FileHit, SearchSpec
from .identity import normalize_path
from .local_search import _linked, parse_filters


@dataclass(frozen=True)
class Coverage:
    root: str
    scanned_at: float
    count: int
    skipped: int
    complete: bool


@dataclass(frozen=True)
class SnapshotPage:
    items: list[FileHit]
    snapshot_total: int
    coverage: Coverage | None
    pending_directories: int | None = None
    stale: bool = False
    generation: str | None = None
    unavailable_roots: tuple[str,...] = ()
    candidate_total: int | None = None


FILE_COLUMNS = ("scope,path,name,directory,extension,size,modified_at,created_at,is_dir,"
                "name_fold,path_search,path_fold,path_order,directory_fold")
FILE_INSERT = f"INSERT INTO files ({FILE_COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)"


def metadata_row(scope: str, path: str, name: str, folder: str, info):
    is_dir = stat.S_ISDIR(info.st_mode)
    modified = datetime.fromtimestamp(info.st_mtime).isoformat(timespec="seconds")
    created = datetime.fromtimestamp(info.st_ctime).isoformat(timespec="seconds")
    ext = "" if is_dir else os.path.splitext(name)[1][1:].lower()
    path_search = path.replace("\\", "/")
    return (scope, path, name, folder, ext, 0 if is_dir else info.st_size,
            modified, created, int(is_dir), name.casefold(), path_search,
            path_search.casefold(), path.casefold(), folder.casefold())


class FileInventory:
    def __init__(self, path: Path, *, retained_scopes: int | None = None):
        if retained_scopes is not None and retained_scopes < 1:
            raise ValueError("At least one scope must be retained")
        self.path = path
        self._retained_scopes = retained_scopes
        self._writer = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS coverage (
                    scope TEXT PRIMARY KEY, root TEXT NOT NULL,
                    scanned_at REAL NOT NULL, count INTEGER NOT NULL,
                    skipped INTEGER NOT NULL, complete INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS files (
                    scope TEXT NOT NULL, path TEXT NOT NULL, name TEXT NOT NULL,
                    directory TEXT NOT NULL, extension TEXT NOT NULL, size INTEGER NOT NULL,
                    modified_at TEXT NOT NULL, created_at TEXT NOT NULL, is_dir INTEGER NOT NULL,
                    name_fold TEXT NOT NULL, path_search TEXT NOT NULL,
                    path_fold TEXT NOT NULL, path_order TEXT NOT NULL, directory_fold TEXT NOT NULL,
                    PRIMARY KEY(scope, path)
                );
                CREATE INDEX IF NOT EXISTS files_name ON files(scope, name_fold, path_order);
            """)

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            db.create_function("matches_glob", 2, fnmatch.fnmatchcase, deterministic=True)
            with db:
                yield db
        finally:
            db.close()

    @contextmanager
    def _search_connection(self, cancel: threading.Event | None):
        # user:解除对 everything 的依赖，让库真的成为 Sunday 的地基+(取消搜索时中止实际 SQLite 查询)
        # A cancelled RPC must stop the underlying SQLite scan, not only
        # discard its result after the worker has finished scanning.
        if cancel is not None and cancel.is_set():
            raise EverythingError("cancelled", "搜索已停止")
        with self._connect() as db:
            if cancel is not None:
                db.set_progress_handler(cancel.is_set, 1000)
            try:
                yield db
                if cancel is not None and cancel.is_set():
                    raise EverythingError("cancelled", "搜索已停止")
            except sqlite3.OperationalError as exc:
                if (cancel is not None and cancel.is_set()
                        and getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_INTERRUPT):
                    raise EverythingError("cancelled", "搜索已停止") from exc
                raise
            finally:
                # Clear before the connection context commits or rolls back.
                if cancel is not None:
                    db.set_progress_handler(None, 0)

    @staticmethod
    def _scope(root: str) -> tuple[str, str]:
        if not root.strip() or not os.path.isabs(root):
            raise ValueError("An absolute explicit scope is required")
        root = normalize_path(root)
        return root, os.path.normcase(root)

    def refresh(self, root: str, cancel: threading.Event, *,
                max_entries: int = 1_000_000, max_seconds: float = 120) -> Coverage:
        """Run off the event loop. Roll back cancelled/failed generations."""
        return self._refresh(root, None, cancel, max_entries, max_seconds)

    def reconcile(self, root: str, changed_parents: list[str], cancel: threading.Event, *,
                  max_entries: int = 1_000_000, max_seconds: float = 120) -> Coverage:
        """Replace only known affected subtrees in one transaction.

        Caller must supply the existing parents of both sides of a rename,
        not the deleted path. On lost notifications/restart use refresh instead.
        This updates a historical snapshot, not a guarantee of live freshness.
        """
        root, _ = self._scope(root)
        parents = []
        for raw in changed_parents:
            folder, _ = self._scope(raw)
            if os.path.commonpath([root, folder]) != root:
                raise ValueError("Changed directory is outside the scope")
            parents.append(folder)
        if not parents:
            raise ValueError("At least one changed parent is required")
        selected = []
        for folder in sorted(set(parents), key=lambda p: (len(p), p)):
            if not any(os.path.commonpath([old, folder]) == old for old in selected):
                selected.append(folder)
        if root in selected:
            return self._refresh(root, None, cancel, max_entries, max_seconds, strict=True)
        return self._refresh(root, selected, cancel, max_entries, max_seconds, strict=True)

    def _refresh(self, root: str, parents: list[str] | None, cancel: threading.Event,
                 max_entries: int, max_seconds: float, *, strict: bool = False) -> Coverage:
        root, scope = self._scope(root)
        if not self._writer.acquire(blocking=False):
            raise EverythingError("search_busy", "索引正在更新")
        try:
            deadline = time.monotonic() + max_seconds

            def directory_info(folder):
                info = os.stat(folder, follow_symlinks=False)
                if _linked(info) or not stat.S_ISDIR(info.st_mode):
                    raise EverythingError("unreadable_scope", "无法索引指定目录")
                return info

            directory_info(root)
            queue = deque(parents if parents is not None else [root])
            count = skipped = inspected = 0
            limited = False
            batch = []

            def check():
                if cancel.is_set():
                    raise EverythingError("cancelled", "索引已停止")
                return inspected >= max_entries or time.monotonic() >= deadline

            def append(path, name, folder, info):
                nonlocal count
                batch.append(metadata_row(scope, path, name, folder, info))
                count += 1

            with self._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                prior = db.execute("SELECT scanned_at,complete FROM coverage WHERE scope=?", (scope,)).fetchone()
                if strict and (prior is None or not prior[1]):
                    raise EverythingError("refresh_required", "A complete baseline is required")
                if parents is None:
                    db.execute("DELETE FROM files WHERE scope=?", (scope,))
                else:
                    for folder in parents:
                        if check():
                            raise EverythingError("refresh_required", "Partial reconciliation was rolled back")
                        # Check each ancestor before traversing an explicitly supplied path.
                        current = Path(root)
                        for part in Path(folder).relative_to(root).parts:
                            current /= part
                            directory_info(str(current))
                        # Require exact indexed spelling: a new/renamed/deleted directory
                        # must be reconciled from its existing parent instead.
                        row = db.execute("SELECT is_dir FROM files WHERE scope=? AND path=?",
                                         (scope, folder)).fetchone()
                        if row is None or not row[0]:
                            raise EverythingError("refresh_required", "Reconcile the existing parent first")
                        prefix = folder + os.sep
                        upper = prefix[:-1] + chr(ord(os.sep) + 1)
                        db.execute("DELETE FROM files WHERE scope=? AND (path=? OR (path>=? AND path<?))",
                                   (scope, folder, prefix, upper))
                        append(folder, os.path.basename(folder), os.path.dirname(folder), directory_info(folder))
                        inspected += 1
                while queue and not limited:
                    folder = queue.popleft()
                    if check():
                        limited = True
                        break
                    try:
                        if _linked(os.stat(folder, follow_symlinks=False)):
                            skipped += 1
                            continue
                        with os.scandir(folder) as entries:
                            for entry in entries:
                                if check():
                                    limited = True
                                    break
                                inspected += 1
                                try:
                                    info = entry.stat(follow_symlinks=False)
                                    if _linked(info):
                                        skipped += 1
                                        continue
                                    append(entry.path, entry.name, folder, info)
                                    if stat.S_ISDIR(info.st_mode):
                                        queue.append(entry.path)
                                except (OSError, OverflowError, ValueError):
                                    skipped += 1
                                if len(batch) >= 2048:
                                    db.executemany(FILE_INSERT, batch)
                                    batch.clear()
                    except OSError:
                        skipped += 1
                if cancel.is_set():
                    raise EverythingError("cancelled", "索引已停止")
                complete = not (limited or skipped or queue)
                if strict and not complete:
                    raise EverythingError("refresh_required", "Partial reconciliation was rolled back")
                if batch:
                    db.executemany(FILE_INSERT, batch)
                if parents is not None:
                    count = db.execute("SELECT count(*) FROM files WHERE scope=?", (scope,)).fetchone()[0]
                    if self._retained_scopes is not None and count > max_entries:
                        raise EverythingError("refresh_required", "The scoped inventory exceeded its entry budget")
                # Timestamp is also the snapshot generation; no two commits in
                # this inventory may share it, even if the wall clock steps back.
                scanned_at = max(time.time(), float(prior[0]) + 0.000001) if prior else time.time()
                coverage = Coverage(root, scanned_at, count, skipped, complete)
                db.execute("INSERT OR REPLACE INTO coverage VALUES (?,?,?,?,?,?)",
                           (scope, root, scanned_at, count, skipped, complete))
                if self._retained_scopes is not None:
                    # Scoped snapshots are a cache, not the permanent asset ledger.
                    # Retain the current scope and the most recently refreshed
                    # others, atomically with the new generation. A cancelled
                    # refresh must never evict an otherwise valid old cursor.
                    expired = db.execute(
                        "SELECT scope FROM coverage WHERE scope<>? ORDER BY scanned_at DESC,scope LIMIT -1 OFFSET ?",
                        (scope, self._retained_scopes - 1),
                    ).fetchall()
                    db.executemany("DELETE FROM files WHERE scope=?", expired)
                    db.executemany("DELETE FROM coverage WHERE scope=?", expired)
                if cancel.is_set():
                    raise EverythingError("cancelled", "Index refresh cancelled")
                return coverage
        finally:
            self._writer.release()

    def search(self, spec: SearchSpec, *, expected_scanned_at: float | None = None,
               catalog_root: str | None = None, catalog_identity: str | None = None,
               catalog_roots: dict[str,str | None] | None = None,
               expected_generation: str | None = None,
               asset_keys: tuple[tuple[str, ...], tuple[str, ...]] | None = None,
               cancel: threading.Event | None = None) -> SnapshotPage:
        spec = spec.normalized()
        global_catalog = catalog_roots is not None
        if global_catalog and (spec.scope or catalog_root is not None or expected_scanned_at is not None):
            raise ValueError("Global catalog requires an empty search scope and a global cursor")
        if not global_catalog and expected_generation is not None:
            raise ValueError("A global cursor cannot address a single catalog")
        scope = "" if global_catalog else self._scope(spec.scope)[1]
        f = parse_filters(spec)
        where = [] if global_catalog else ["scope=?"]
        if global_catalog:
            args = []
        elif catalog_root is not None:
            # One inventory for an entire root: subdirectory searches are
            # a prefix restriction, not additional copies of the metadata.
            requested = scope
            _, scope = self._scope(catalog_root)
            if os.path.commonpath([scope, requested]) != scope:
                raise ValueError("Search scope is outside the catalog")
            args = [scope]
            if requested != scope:
                col = "path_fold" if os.name == "nt" else "path_search"
                prefix = requested.replace("\\", "/").rstrip("/") + "/"
                if os.name == "nt":
                    prefix = prefix.casefold()
                where.append(f"{col}>=? AND {col}<?")
                args.extend((prefix, prefix[:-1] + "0"))
                if os.name == "nt":
                    # Unicode casefold is useful for fuzzy search, but is not
                    # a Windows directory identity (e.g. straße and strasse).
                    # Keep the indexed range as a candidate filter, then
                    # verify the actual normalized path boundary.
                    path_key_prefix = requested.replace("\\", "/").rstrip("/") + "/"
                    # Fast path covers ordinary path spellings and ASCII
                    # case differences using SQLite itself; only unusual
                    # Unicode spellings call the Python path normalizer.
                    where.append("(CASE WHEN substr(path_search,1,?)=? COLLATE NOCASE "
                                 "THEN 1 ELSE substr(scope_path_key(path),1,?)=? END)")
                    args.extend((len(path_key_prefix), path_key_prefix,
                                 len(path_key_prefix), path_key_prefix))
        else:
            args = [scope]
        if spec.folders_only:
            where.append("is_dir=1")
        if f.required or f.low is not None or f.high is not None:
            where.append("is_dir=0")
        for group in f.required:
            where.append("extension IN (" + ",".join("?" for _ in group) + ")")
            args.extend(sorted(group))
        for op, value in ((">=", f.low), ("<=", f.high)):
            if value is not None:
                where.append("size" + op + "?")
                # SQLite integer range; clamp huge values without binding overflow.
                if value > 2**63 - 1:
                    where[-1] = "0" if op == ">=" else "1"
                else:
                    args.append(value)
        for col, day in (("modified_at", f.dm), ("created_at", f.dc)):
            if day:
                where.append(col + ">=?")
                args.append(day.isoformat())
        for word, pattern, path in f.words:
            col = ("path_search" if spec.case_sensitive else "path_fold") if path else (
                "name" if spec.case_sensitive else "name_fold")
            if path:
                word = word.replace("\\", "/")
            where.append(f"matches_glob({col}, ?)" if pattern else f"instr({col}, ?)>0")
            args.append(word)
        col = {"size": "size", "path": "directory_fold", "date_modified": "modified_at",
               "date_created": "created_at"}.get(spec.sort, "name_fold")
        direction = "DESC" if spec.descending else "ASC"
        with self._search_connection(cancel) as db:
            if catalog_root is not None and os.name == "nt" and requested != scope:
                db.create_function("scope_path_key", 1,
                                   lambda path: os.path.normcase(path).replace("\\", "/"),
                                   deterministic=True)
            db.execute("BEGIN")
            generation = None
            unavailable = []
            if global_catalog:
                # Every volume is pinned to the SAME read transaction. Do not
                # merge separately sorted pages or use the newest timestamp
                # alone: updating an older volume must invalidate pagination.
                states = []
                valid_scopes = []
                stamps = []
                count = skipped = pending = 0
                stale = False
                complete = bool(catalog_roots)
                for root, identity in sorted(catalog_roots.items()):
                    # Already normalized by the catalog owner.
                    root_scope = os.path.normcase(root)
                    row = None if identity is None else db.execute(
                        "SELECT c.scanned_at,c.count,c.skipped,c.complete,t.identity,t.pending,t.stale,t.event_pending "
                        "FROM coverage c JOIN traversal t ON t.scope=c.scope WHERE c.scope=?",(root_scope,)).fetchone()
                    if identity is None or row is None or row[4] != identity:
                        unavailable.append(root)
                        states.append((root,identity,None))
                        stale = True
                        complete = False
                        continue
                    stamp,total_rows,omitted,covered,_,queue,old,events = row
                    states.append((root,identity,*row))
                    stamps.append(stamp)
                    count += total_rows
                    skipped += omitted
                    pending += queue
                    stale = stale or bool(old or events)
                    complete = complete and bool(covered)
                    valid_scopes.append(root_scope)
                generation = hashlib.sha256(json.dumps(states,ensure_ascii=False,separators=(",",":")).encode("utf-8")).hexdigest()
                if expected_generation is not None and expected_generation != generation:
                    raise EverythingError("snapshot_changed","File inventory changed; restart pagination")
                coverage = Coverage("",max(stamps,default=0.0),count,skipped,complete)
                progress = (pending,stale,None,0)
                if not valid_scopes:
                    return SnapshotPage([],0,coverage,pending,stale,generation,tuple(unavailable))
                where.insert(0,"scope IN (" + ",".join("?" for _ in valid_scopes) + ")")
                args[:0] = valid_scopes
            else:
                row = db.execute("SELECT root,scanned_at,count,skipped,complete FROM coverage WHERE scope=?",
                                 (scope,)).fetchone()
                if expected_scanned_at is not None and (row is None or row[1] != expected_scanned_at):
                    raise EverythingError("snapshot_changed", "File inventory changed; restart pagination")
                if row is None:
                    return SnapshotPage([], 0, None)
                coverage = Coverage(*row[:4], bool(row[4]))
                progress = None
                if catalog_root is not None:
                    progress = db.execute("SELECT pending,stale,identity,event_pending FROM traversal WHERE scope=?", (scope,)).fetchone()
                    if progress is None or progress[2] != catalog_identity:
                        raise EverythingError("refresh_required", "Catalog root changed")
            clause = " FROM files WHERE " + " AND ".join(where)
            # Full-root browsing already has an exact row count in the same
            # committed generation, including partial/historical snapshots.
            # Avoid walking the entire name index for each page. Prefix and
            # other filtered queries still require their actual match count.
            total = (coverage.count if len(where) == 1 else
                     db.execute("SELECT count(*)" + clause, args).fetchone()[0])
            candidate_total = None
            fields = "path,name,directory,extension,size,modified_at,created_at,is_dir"
            order = f" ORDER BY {col} {direction},path_order {direction},path {direction} LIMIT ? OFFSET ?"

            def fetch_page(conditions, parameters, limit, offset):
                clause = " FROM files WHERE " + " AND ".join(conditions)
                if global_catalog and col == "name_fold" and 1 < len(valid_scopes) <= 26:
                    # Merge ordered per-volume index walks, not all matches
                    # into a temporary B-tree. Keep the existing name index.
                    scopes = list(dict.fromkeys(valid_scopes))
                    filters = parameters[len(valid_scopes):]
                    if len(scopes) * (1 + len(filters)) <= 900:
                        branch = "SELECT " + fields + ",name_fold,path_order FROM files WHERE " + " AND ".join(["scope=?", *conditions[1:]])
                        query = " UNION ALL ".join(branch for _ in scopes)
                        bindings = [value for root in scopes for value in (root, *filters)]
                        return db.execute(query + order, [*bindings, limit, offset]).fetchall()
                return db.execute("SELECT " + fields + clause + order, [*parameters, limit, offset]).fetchall()

            if asset_keys and asset_keys[0]:
                keys, paths = asset_keys
                # Unknown hints are never excluded, including old snapshots
                # during migration or files without a readable strong ID.
                condition = "(asset_identity IS NULL OR asset_identity IN (" + ",".join("?" for _ in keys) + ") OR path_fold IN (" + ",".join("?" for _ in paths) + "))"
                # This is a bounded sparse-candidate accelerator, not a new
                # source of truth. If many paths have unknown identities,
                # fall back to the original paginated scan without materializing
                # them all or counting them twice.
                candidates = fetch_page([*where, condition], [*args, *keys, *paths], 501, 0)
                if len(candidates) <= 500:
                    candidate_total = len(candidates)
                    rows = candidates[spec.offset:spec.offset + spec.limit]
            if candidate_total is None:
                rows = fetch_page(where, args, spec.limit, spec.offset)
        return SnapshotPage([FileHit(*r[:7], "D" if r[7] else "", bool(r[7])) for r in rows],
                            total, coverage, progress[0] if progress else None,
                            bool(progress[1] or progress[3]) if progress else False,generation,tuple(unavailable),candidate_total)



class TrackedInventory:
    """Lazy, bounded inventory for the current explicitly scoped search.

    Keep a single native watch per service; changing scope or restarting
    establishes a new baseline. Persisted pages alone never establish freshness.
    Events that arrive during scanning remain queued for the next search.
    """
    def __init__(self, path: Path):
        from .file_changes import DirectoryChanges
        self.path = path
        self._lock = threading.Lock()
        self._index = None
        self._watch = None
        self._scope = None
        self._open_watch = DirectoryChanges
        self._needs_refresh = True

    def close(self):
        with self._lock:
            self._close_watch()

    def _close_watch(self):
        if self._watch is not None:
            self._watch.close()
            self._watch = None
        self._needs_refresh = True

    def query(self, spec: SearchSpec, cancel: threading.Event, *,
              expected_scanned_at: float | None = None) -> SnapshotPage:
        from .file_changes import ChangesLost
        root, _ = FileInventory._scope(spec.scope)
        parse_filters(spec)
        if not self._lock.acquire(blocking=False):
            raise EverythingError("search_busy", "本机索引正在更新")
        try:
            if cancel.is_set():
                raise EverythingError("cancelled", "搜索已停止")
            if self._index is None:
                self._index = FileInventory(self.path, retained_scopes=4)
            # Continuation stays on the committed generation regardless of
            # pending events. A new search consumes changes and may advance it.
            if expected_scanned_at is not None:
                return self._index.search(spec, expected_scanned_at=expected_scanned_at, cancel=cancel)
            if self._scope != root:
                self._close_watch()
                self._scope = root
            if self._watch is None:
                try:
                    self._watch = self._open_watch(root)
                except (OSError, ChangesLost):
                    self._needs_refresh = True
            parents = set()
            if self._watch is not None:
                try:
                    parents = self._watch.drain()
                except (OSError, ChangesLost):
                    self._close_watch()
                    # Re-arm before full refresh so changes during the scan are
                    # retained, even after a lost stream.
                    try:
                        self._watch = self._open_watch(root)
                    except (OSError, ChangesLost):
                        pass
            bounds = dict(max_entries=40_000, max_seconds=1.2)
            if self._needs_refresh or parents:
                # If consumed events cannot be committed, the next query must
                # rebuild, not silently treat the stale baseline as current.
                rebuild = self._needs_refresh
                self._needs_refresh = True
                if not rebuild:
                    try:
                        self._index.reconcile(root, list(parents), cancel, **bounds)
                    except EverythingError as exc:
                        if exc.code not in {"refresh_required", "unreadable_scope"}:
                            raise
                        rebuild = True
                    except (OSError, ValueError):
                        rebuild = True
                if rebuild:
                    self._index.refresh(root, cancel, **bounds)
                # Partial coverage remains visibly partial. Future changes or
                # a new scope trigger a bounded rebuild, never a busy loop.
                self._needs_refresh = self._watch is None
            return self._index.search(spec, cancel=cancel)
        finally:
            self._lock.release()
