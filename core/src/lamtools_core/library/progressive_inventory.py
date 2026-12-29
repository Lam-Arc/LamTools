"""Progressive metadata catalog for an explicitly selected local root.

The frontier is durable; the directory iterator lives across short work
slices. No automatic drive discovery, automatic start or content reads.
A restart retains the previous catalog but progressively reconciles the root.
Lost notifications cannot be reconstructed from a traversal cursor. The caller owns activation.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import stat
import threading
import time

from .everything import EverythingError, SearchSpec
from .file_inventory import FileInventory, Coverage, SnapshotPage, metadata_row, FILE_COLUMNS
from .identity import _win32_identity
from .local_search import _linked
from .file_changes import Change, ChangesLost, DirectoryChanges


@dataclass(frozen=True)
class BuildProgress:
    coverage: Coverage
    pending: int
    inspected: int
    stale: bool
    repairing: bool = False
    event_pending: int = 0

    @property
    def finished(self) -> bool:
        return self.pending == 0 and not self.repairing and not self.event_pending


class ProgressiveInventory:
    """One local root, one path catalog, one bounded writer.

    This is a historical catalog until a live change tracker is connected.
    'finished' means traversal ended, not that every file was accessible or
    that no changes occurred during traversal.
    """
    def __init__(self, path: Path, root: str, *, live: bool = False):
        self.index = FileInventory(path)
        self.path = path
        self.live = live
        self._changes: dict[str, Change] = {}
        self._pruning: set[str] = set()
        self.root, self.scope = self.index._scope(root)
        self._lock = threading.Lock()
        self._lifecycle = threading.Lock()
        self._background = None
        self._stop = threading.Event()
        self._closed = False
        self.failure = None
        self._entries = None
        self._folder = None
        self._excluded = {os.path.normcase(str(path.resolve()) + suffix)
                          for suffix in ("", "-wal", "-shm", "-journal")}
        self._excluded_parent = os.path.normcase(str(path.resolve().parent))
        self._needs_stale = False
        self._epoch = 0
        self._identity = self._root_identity()
        with self.index._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS traversal (
                    scope TEXT PRIMARY KEY, identity TEXT NOT NULL,
                    inspected INTEGER NOT NULL, stale INTEGER NOT NULL, pending INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS frontier (
                    id INTEGER PRIMARY KEY, scope TEXT NOT NULL, folder TEXT NOT NULL,
                    UNIQUE(scope,folder)
                );
                CREATE INDEX IF NOT EXISTS frontier_scope ON frontier(scope,id);
                CREATE INDEX IF NOT EXISTS files_path_fold ON files(scope,path_fold);
            """)
            db.execute("BEGIN IMMEDIATE")
            if "seen_epoch" not in {r[1] for r in db.execute("PRAGMA table_info(files)")}:
                db.execute("ALTER TABLE files ADD COLUMN seen_epoch INTEGER NOT NULL DEFAULT 0")
            if "asset_identity" not in {r[1] for r in db.execute("PRAGMA table_info(files)")}:
                db.execute("ALTER TABLE files ADD COLUMN asset_identity TEXT")
            if "repairing" not in {r[1] for r in db.execute("PRAGMA table_info(traversal)")}:
                db.execute("ALTER TABLE traversal ADD COLUMN repairing INTEGER NOT NULL DEFAULT 0")
            if "event_pending" not in {r[1] for r in db.execute("PRAGMA table_info(traversal)")}:
                db.execute("ALTER TABLE traversal ADD COLUMN event_pending INTEGER NOT NULL DEFAULT 0")
            if "folder_fold" not in {r[1] for r in db.execute("PRAGMA table_info(frontier)")}:
                db.execute("ALTER TABLE frontier ADD COLUMN folder_fold TEXT NOT NULL DEFAULT ''")
                # Existing roots may contain Unicode; use the exact same
                # Python casefold as the file catalog rather than SQL lower().
                rows = db.execute("SELECT id,folder FROM frontier").fetchall()
                db.executemany("UPDATE frontier SET folder_fold=? WHERE id=?",
                               [(self._fold(folder),i) for i,folder in rows])
            db.execute("CREATE INDEX IF NOT EXISTS frontier_fold ON frontier(scope,folder_fold)")
            db.execute("CREATE INDEX IF NOT EXISTS files_epoch ON files(scope,seen_epoch)")
            prior = db.execute("SELECT identity FROM traversal WHERE scope=?", (self.scope,)).fetchone()
            if prior is None or prior[0] != self._identity:
                self._reset(db)
            else:
                self._begin_repair(db)

    def _begin_repair(self, db):
        # Keep the old catalog available with explicit historical coverage
        # while the new pass converges. Never infer offline changes from
        # directory mtimes: file content/size changes need not affect them.
        self._close_iterator()
        maximum = db.execute("SELECT max(seen_epoch) FROM files WHERE scope=?", (self.scope,)).fetchone()[0]
        self._epoch = max(time.time_ns(), (maximum or 0) + 1)
        db.execute("DELETE FROM frontier WHERE scope=?", (self.scope,))
        db.execute("INSERT INTO frontier(scope,folder,folder_fold) VALUES (?,?,?)", (self.scope,self.root,self._fold(self.root)))
        db.execute("UPDATE traversal SET stale=1,repairing=1,pending=1,inspected=0,event_pending=0 WHERE scope=?", (self.scope,))
        db.execute("UPDATE coverage SET complete=0,skipped=0,scanned_at=max(scanned_at+0.000001,?) WHERE scope=?",
                   (time.time(),self.scope))

    def _root_identity(self) -> str:
        info = os.stat(self.root, follow_symlinks=False)
        if _linked(info) or not stat.S_ISDIR(info.st_mode):
            raise EverythingError("unreadable_scope", "无法索引指定目录")
        # st_dev identifies the mounted volume; st_ino detects replaced roots.
        # If the OS cannot identify this directory, distrust the saved catalog.
        if not info.st_ino:
            raise EverythingError("unreadable_scope", "无法确认索引目录身份")
        return f"{info.st_dev}:{info.st_ino}"

    def _reset(self, db):
        self._close_iterator()
        self._epoch = 0
        prior = db.execute("SELECT scanned_at FROM coverage WHERE scope=?", (self.scope,)).fetchone()
        stamp = max(time.time(), prior[0] + .000001) if prior else time.time()
        db.execute("DELETE FROM files WHERE scope=?", (self.scope,))
        db.execute("DELETE FROM frontier WHERE scope=?", (self.scope,))
        db.execute("INSERT INTO frontier(scope,folder,folder_fold) VALUES (?,?,?)", (self.scope,self.root,self._fold(self.root)))
        db.execute("INSERT OR REPLACE INTO traversal(scope,identity,inspected,stale,pending,repairing,event_pending) VALUES (?,?,0,0,1,0,0)", (self.scope,self._identity))
        db.execute("INSERT OR REPLACE INTO coverage VALUES (?,?,?,?,0,0)",
                   (self.scope,self.root,stamp,0))

    def _close_iterator(self):
        if self._entries is not None:
            self._entries.close()
        self._entries = self._folder = None

    @property
    def running(self) -> bool:
        with self._lifecycle:
            return self._background is not None and self._background.is_alive()

    def start(self) -> bool:
        """Explicit, low-duty worker. Queries never wait for a traversal slice."""
        with self._lifecycle:
            if self._closed:
                raise RuntimeError("Catalog is closed")
            if self._background is not None and self._background.is_alive():
                return False
            self.failure = None
            self._stop.clear()
            self._background = threading.Thread(target=self._build, name="library-index", daemon=True)
            self._background.start()
            return True

    def _build(self):
        try:
            if self.live:
                self._maintain()
                return
            while not self._stop.is_set():
                progress = self.step(self._stop, max_entries=2048, max_seconds=.10)
                if progress.finished:
                    return
                # Keep disk and CPU available for the foreground application.
                self._stop.wait(.15)
        except Exception as exc:
            self.failure = f"{type(exc).__name__}: {exc}"
        finally:
            if self._closed:
                with self._lock:
                    self._close_iterator()

    def pause(self, timeout: float = .5) -> bool:
        with self._lifecycle:
            worker = self._background
            self._stop.set()
        if worker is not None:
            worker.join(max(0,timeout))
            return not worker.is_alive()
        return True

    def close(self):
        with self._lifecycle:
            self._closed = True
        if self.pause():
            with self._lock:
                self._close_iterator()
        # A blocking OS read may still be unwinding; the worker closes the
        # iterator in its finally clause, not from a second thread.

    def _progress(self, db) -> BuildProgress:
        row = db.execute("SELECT root,scanned_at,count,skipped,complete FROM coverage WHERE scope=?",
                         (self.scope,)).fetchone()
        inspected, stale, pending, repairing, events = db.execute("SELECT inspected,stale,pending,repairing,event_pending FROM traversal WHERE scope=?",
                                     (self.scope,)).fetchone()
        return BuildProgress(Coverage(*row[:4],bool(row[4])),pending,inspected,bool(stale),bool(repairing),events)

    def progress(self) -> BuildProgress:
        with self.index._connect() as db:
            db.execute("BEGIN")
            return self._progress(db)

    def _open_folder(self, folder: str):
        # A parent could have been replaced by a junction while queued.
        current = Path(self.root)
        for part in Path(folder).relative_to(current).parts:
            current /= part
            info = os.stat(current, follow_symlinks=False)
            if _linked(info) or not stat.S_ISDIR(info.st_mode):
                raise OSError("Directory changed")
        self._entries = os.scandir(folder)
        self._folder = folder

    def step(self, cancel: threading.Event, *, max_entries: int = 2048,
             max_seconds: float = .15) -> BuildProgress:
        """Publish a bounded batch; cancellation pauses, not discards progress."""
        if max_entries <= 0 or max_seconds <= 0:
            raise ValueError("A positive slice budget is required")
        if not self._lock.acquire(blocking=False):
            raise EverythingError("search_busy", "索引正在更新")
        previous_identity, previous_epoch = self._identity, self._epoch
        try:
            if cancel.is_set():
                return self.progress()
            current_identity = self._root_identity()
            deadline = time.monotonic() + max_seconds
            with self.index._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                if current_identity != self._identity:
                    self._identity = current_identity
                    self._reset(db)
                if self._needs_stale:
                    db.execute("UPDATE traversal SET stale=1 WHERE scope=?", (self.scope,))
                    db.execute("UPDATE coverage SET complete=0,scanned_at=max(scanned_at+0.000001,?) WHERE scope=?",
                               (time.time(),self.scope))
                state = self._progress(db)
                inspected = skipped = 0
                count, pending = state.coverage.count, state.pending
                changed = False
                while not cancel.is_set() and inspected < max_entries and time.monotonic() < deadline:
                    if self._entries is None:
                        next_folder = db.execute("SELECT folder FROM frontier WHERE scope=? ORDER BY id LIMIT 1",
                                                 (self.scope,)).fetchone()
                        if not next_folder:
                            break
                        folder = next_folder[0]
                        # Empty/inaccessible directories count towards the slice
                        # budget too; otherwise millions could monopolize I/O.
                        inspected += 1
                        try:
                            self._open_folder(folder)
                        except OSError:
                            skipped += 1
                            changed = True
                            pending -= db.execute("DELETE FROM frontier WHERE scope=? AND folder=?", (self.scope,folder)).rowcount
                            continue
                        if inspected >= max_entries:
                            break
                    folder = self._folder
                    try:
                        entry = next(self._entries)
                    except (StopIteration, OSError) as exc:
                        skipped += int(isinstance(exc, OSError))
                        self._close_iterator()
                        pending -= db.execute("DELETE FROM frontier WHERE scope=? AND folder=?", (self.scope,folder)).rowcount
                        changed = True
                        continue
                    inspected += 1
                    changed = True
                    if os.path.normcase(entry.path) in self._excluded:
                        continue
                    try:
                        # A change may have been handled between slices while
                        # this directory's native enumeration was buffered.
                        # Never resurrect a deleted or renamed entry using
                        # cached DirEntry metadata in the watched catalog.
                        info = (self._safe_info(entry.path) if self.live
                                else entry.stat(follow_symlinks=False))
                        if info is None:
                            continue
                        if _linked(info):
                            skipped += 1
                            continue
                        row = metadata_row(self.scope,entry.path,entry.name,folder,info)
                    except (OSError, OverflowError, ValueError):
                        skipped += 1
                        continue
                    columns = FILE_COLUMNS + ",seen_epoch,asset_identity"
                    values = (*row,self._epoch,self._asset_identity(entry.path))
                    inserted = db.execute(f"INSERT OR IGNORE INTO files ({columns}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", values).rowcount
                    count += inserted
                    if not inserted:
                        db.execute(f"INSERT OR REPLACE INTO files ({columns}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", values)
                    if row[8]:
                        pending += db.execute("INSERT OR IGNORE INTO frontier(scope,folder,folder_fold) VALUES (?,?,?)",
                                              (self.scope,entry.path,self._fold(entry.path))).rowcount
                repairing = state.repairing
                # Once every accessible folder has been revisited, prune unseen
                # records in bounded transactions. Old records remain marked
                # historical until all of these commits have completed.
                if repairing and not pending and not cancel.is_set() and inspected < max_entries and time.monotonic() < deadline:
                    remaining = max_entries - inspected
                    removed = db.execute(
                        "DELETE FROM files WHERE rowid IN (SELECT rowid FROM files WHERE scope=? AND seen_epoch<? LIMIT ?)",
                        (self.scope,self._epoch,remaining)).rowcount
                    count -= removed
                    inspected += removed
                    changed = True
                    if removed < remaining:
                        repairing = False
                if changed or inspected:
                    # Root was not replaced during this batch. A disappearing
                    # root invalidates the slice instead of mixing volumes.
                    if self._root_identity() != self._identity:
                        raise EverythingError("refresh_required", "索引目录已更换")
                    skipped += state.coverage.skipped
                    stamp = max(time.time(), state.coverage.scanned_at + .000001)
                    db.execute("UPDATE coverage SET scanned_at=?,count=?,skipped=?,complete=? WHERE scope=?",
                               (stamp,count,skipped,int(not pending and not skipped and not repairing and not state.event_pending and (state.repairing or not state.stale)),self.scope))
                    db.execute("UPDATE traversal SET inspected=inspected+?,pending=?,repairing=?,stale=? WHERE scope=?",
                               (inspected,pending,int(repairing),int(repairing or (state.stale and not state.repairing)),self.scope))
                result = self._progress(db)
            self._needs_stale = False
            return result
        except BaseException:
            # A transaction failure must not lose already-consumed entries.
            # Reopen the same durable frontier directory on the next slice.
            self._close_iterator()
            self._identity, self._epoch = previous_identity, previous_epoch
            self._needs_stale = True
            raise
        finally:
            self._lock.release()

    @staticmethod
    def _fold(path: str) -> str:
        return path.replace("\\", "/").casefold()

    @staticmethod
    def _event_key(path: str) -> str:
        return os.path.normcase(path).replace("\\","/")

    def _asset_identity(self, path: str) -> str | None:
        if not self.live:
            return None
        try:
            result = _win32_identity(path)
        except OSError:
            return None
        return result[0] if result else None

    def _safe_info(self, path: str):
        """Read only the selected root's non-reparse ancestor chain."""
        current = Path(self.root)
        for part in Path(path).relative_to(current).parts:
            current /= part
            try:
                info = os.stat(current, follow_symlinks=False)
            except (FileNotFoundError, NotADirectoryError):
                return None
            if _linked(info):
                raise PermissionError('Record crosses a reparse point')
            if current != Path(path) and not stat.S_ISDIR(info.st_mode):
                return None
        return info

    def _queue_changes(self, events: list[Change]):
        for event in events:
            key = os.path.normcase(event.path)
            if key in self._excluded:
                continue
            # A database's own directory timestamp is not worth continuously
            # rewriting its metadata. Other children remain indexed normally.
            if event.action == 3 and key == self._excluded_parent:
                continue
            previous = self._changes.get(key)
            # A directory creation/replacement must not be forgotten merely
            # because a subsequent last-write notification arrived.
            action = previous.action if previous and event.action == 3 else event.action
            self._changes[key] = Change(event.path,action)
        if len(self._changes) > 50_000:
            raise ChangesLost("too many pending changes")

    def _historical(self):
        with self._lock, self.index._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE traversal SET stale=1,event_pending=0 WHERE scope=?", (self.scope,))
            db.execute("UPDATE coverage SET complete=0,scanned_at=max(scanned_at+0.000001,?) WHERE scope=?",
                       (time.time(),self.scope))

    def _reopen_baseline(self):
        with self._lock, self.index._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = self._root_identity()
            if current != self._identity:
                self._identity = current
                self._reset(db)
            else:
                self._begin_repair(db)
            self._changes.clear()
            self._pruning.clear()
            return self._progress(db)

    def _prune(self, db, table, field, folded, budget, path):
        # Exact path and descendants only, never a sibling with a shared name.
        # Fixed table/column names supplied by the caller, not notification data.
        prefix = folded + "/"
        upper = folded + "0"
        actual = "path" if table == "files" else "folder"
        key = self._event_key(path)
        key_prefix = key + "/"
        removed = db.execute(
            f"DELETE FROM {table} WHERE rowid IN (SELECT rowid FROM {table} WHERE scope=? AND {field}=? AND event_key({actual})=? LIMIT ?)",
            (self.scope,folded,key,budget)).rowcount
        if removed < budget:
            removed += db.execute(
                f"DELETE FROM {table} WHERE rowid IN (SELECT rowid FROM {table} WHERE scope=? AND {field}>=? AND {field}<? AND substr(event_key({actual}),1,?)=? LIMIT ?)",
                (self.scope,prefix,upper,len(key_prefix),key_prefix,budget-removed)).rowcount
        return removed

    def _apply_events(self, cancel, *, max_entries=2048, max_seconds=.10):
        """Converge changed files directly and enqueue only changed directory trees."""
        with self._lock, self.index._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.create_function("event_key",1,self._event_key,deterministic=True)
            old = self._progress(db)
            count, pending, skipped = old.coverage.count, old.pending, old.coverage.skipped
            deadline = time.monotonic() + max_seconds
            spent = 0
            completed = []
            for key, change in self._changes.items():
                if cancel.is_set() or spent >= max_entries or time.monotonic() >= deadline:
                    break
                path = change.path
                folded = self._fold(path)
                try:
                    info = self._safe_info(path)
                except PermissionError:
                    # The path may no longer be readable; remove old metadata
                    # rather than claim the inaccessible object is verified.
                    info = None
                    skipped += 1
                existing = db.execute("SELECT path,is_dir FROM files WHERE scope=? AND path_fold=? AND event_key(path)=?",
                                      (self.scope,folded,self._event_key(path))).fetchone()
                is_dir = info is not None and stat.S_ISDIR(info.st_mode)
                # A changed directory name or created/replaced directory may
                # have descendants at its former spelling. Prune in slices,
                # then scan only that tree. Directory last-write is cheap.
                prune = key in self._pruning or info is None or (existing and (bool(existing[1]) != is_dir or existing[0] != path)) or (is_dir and change.action != 3)
                if prune:
                    self._pruning.add(key)
                    if self._folder is not None:
                        current = self._event_key(self._folder)
                        actual = self._event_key(path)
                        if current == actual or current.startswith(actual + "/"):
                            self._close_iterator()
                    removed = self._prune(db,"files","path_fold",folded,max_entries-spent,path)
                    spent += removed
                    count -= removed
                    if spent >= max_entries:
                        break
                    removed = self._prune(db,"frontier","folder_fold",folded,max_entries-spent,path)
                    spent += removed
                    pending -= removed
                    if spent >= max_entries:
                        break
                if info is not None:
                    row = metadata_row(self.scope,path,os.path.basename(path),os.path.dirname(path),info)
                    columns = FILE_COLUMNS + ",seen_epoch,asset_identity"
                    values = (*row,self._epoch,self._asset_identity(path))
                    inserted = db.execute(f"INSERT OR IGNORE INTO files ({columns}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",values).rowcount
                    count += inserted
                    if not inserted:
                        db.execute(f"INSERT OR REPLACE INTO files ({columns}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",values)
                    if is_dir and (prune or existing is None):
                        pending += db.execute("INSERT OR IGNORE INTO frontier(scope,folder,folder_fold) VALUES (?,?,?)",
                                              (self.scope,path,folded)).rowcount
                spent += 1
                completed.append(key)
            if self._root_identity() != self._identity:
                raise ChangesLost("catalog root replaced")
            remaining = len(self._changes) - len(completed)
            stamp = max(time.time(),old.coverage.scanned_at + .000001)
            db.execute("UPDATE coverage SET count=?,skipped=?,complete=?,scanned_at=? WHERE scope=?",
                       (count,skipped,int(not pending and not skipped and not remaining and not old.repairing and not old.stale),
                        stamp,self.scope))
            db.execute("UPDATE traversal SET pending=?,event_pending=? WHERE scope=?", (pending,remaining,self.scope))
        for key in completed:
            del self._changes[key]
            self._pruning.discard(key)
        return self.progress()

    def _maintain(self):
        """Keep one native watch armed while building and after convergence."""
        watch = None
        delay = .15
        state = None
        try:
            while not self._stop.is_set():
                try:
                    if watch is None:
                        # A fixed volume can see hundreds of changes while a
                        # bounded write slice is running. Keep the legacy
                        # scoped/network watch at 64 KiB; reserve 1 MiB per
                        # native local catalog to avoid needless full repair.
                        watch = DirectoryChanges(self.root, buffer_size=1024 * 1024
                                                 if not self.root.startswith("\\") else 65536)
                        # The interval without a watch is unobservable.
                        state = self._reopen_baseline()
                    self._queue_changes(watch.drain_events())
                    if self._changes:
                        state = self._apply_events(self._stop)
                    # Do not enumerate a subtree with an unfinished prune.
                    # Other queued changes can converge between traversal
                    # slices, without starving initial indexing on a busy drive.
                    if not self._pruning and state is not None and (state.pending or state.repairing):
                        state = self.step(self._stop,max_entries=2048,max_seconds=.10)
                    # Drain after each batch on the next iteration. Backoff
                    # after loss rather than hammering a busy/disconnected disk.
                    if state is not None and state.finished:
                        delay = .15
                    self.failure = None
                    self._stop.wait(.15)
                except (ChangesLost, OSError, EverythingError) as exc:
                    if watch is not None:
                        watch.close()
                        watch = None
                    self._changes.clear()
                    self._pruning.clear()
                    self._historical()
                    self.failure = f"{type(exc).__name__}: {exc}"
                    delay = min(15,max(.5,delay*2))
                    self._stop.wait(delay)
        finally:
            if watch is not None:
                watch.close()
            self._changes.clear()
            self._pruning.clear()
            with self._lock:
                self._close_iterator()
            self._historical()

    def query(self, spec: SearchSpec, cancel: threading.Event, *,
              expected_scanned_at: float | None = None,
              asset_keys: tuple[tuple[str, ...], tuple[str, ...]] | None = None) -> SnapshotPage:
        if cancel.is_set():
            raise EverythingError("cancelled", "搜索已停止")
        current = self._root_identity()
        page = self.index.search(spec, expected_scanned_at=expected_scanned_at,
                                 catalog_root=self.root, catalog_identity=current, asset_keys=asset_keys, cancel=cancel)
        if self._root_identity() != current:
            raise EverythingError("refresh_required", "索引目录已更换")
        return page


def fixed_local_roots() -> tuple[str, ...]:
    """Only fixed Windows drive letters, without enumerating any contents."""
    if os.name != "nt":
        return ()
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32",use_last_error=True)
    logical = kernel.GetLogicalDrives
    logical.argtypes = []
    logical.restype = wintypes.DWORD
    drive_type = kernel.GetDriveTypeW
    drive_type.argtypes = [wintypes.LPCWSTR]
    drive_type.restype = wintypes.UINT
    mask = logical()
    return tuple(f"{chr(65+i)}:\\" for i in range(26)
                 if mask & (1<<i) and drive_type(f"{chr(65+i)}:\\") == 3)


class LocalCatalogs:
    """One DB and one query over explicitly selected, disjoint local roots.

    Startup, including any drive discovery, belongs to the caller. An
    unavailable or replaced root contributes no stale paths to global search.
    """

    def __init__(self, path: Path, roots: list[str], *, live: bool = True):
        self.path = path
        self.index = FileInventory(path)
        self.live = live
        self.roots = tuple(dict.fromkeys(self.index._scope(root)[0] for root in roots))
        for i, root in enumerate(self.roots):
            for other in self.roots[:i]:
                try:
                    overlap = os.path.commonpath([os.path.normcase(root),os.path.normcase(other)])
                except ValueError:
                    continue  # Different mounted volumes.
                if overlap in (os.path.normcase(root),os.path.normcase(other)):
                    raise ValueError("Catalog roots must not overlap")
        self._catalogs: dict[str,ProgressiveInventory] = {}
        self._lock = threading.Lock()
        self._closed = False

    def start(self):
        """Start existing roots, retry those that have become accessible."""
        with self._lock:
            if self._closed:
                raise RuntimeError("Catalogs are closed")
            for root in self.roots:
                catalog = self._catalogs.get(root)
                if catalog is None:
                    try:
                        catalog = ProgressiveInventory(self.path,root,live=self.live)
                    except (OSError,EverythingError):
                        continue
                    self._catalogs[root] = catalog
            for catalog in self._catalogs.values():
                catalog.start()

    def _snapshot(self):
        with self._lock:
            return dict(self._catalogs)

    def pause(self, timeout: float = .5) -> bool:
        results = [catalog.pause(timeout) for catalog in self._snapshot().values()]
        return all(results)

    def close(self):
        with self._lock:
            self._closed = True
            catalogs = list(self._catalogs.values())
        for catalog in catalogs:
            catalog.close()

    def progress(self) -> dict[str,BuildProgress | None]:
        catalogs = self._snapshot()
        return {root:catalogs[root].progress() if root in catalogs else None for root in self.roots}

    def worker_state(self) -> dict[str, tuple[bool, str | None]]:
        """Report actual worker liveness separately from durable coverage."""
        catalogs = self._snapshot()
        return {root: (catalogs[root].running, catalogs[root].failure) if root in catalogs
                else (False, None) for root in self.roots}

    def _identities(self, catalogs):
        result = {}
        for root in self.roots:
            catalog = catalogs.get(root)
            try:
                result[root] = catalog._root_identity() if catalog is not None else None
            except (OSError,EverythingError):
                result[root] = None
        return result

    def query(self, spec: SearchSpec, cancel: threading.Event, *,
              expected_scanned_at: float | None = None,
              expected_generation: str | None = None,
              asset_keys: tuple[tuple[str, ...], tuple[str, ...]] | None = None) -> SnapshotPage:
        if cancel.is_set():
            raise EverythingError("cancelled","Search cancelled")
        catalogs = self._snapshot()
        if spec.scope:
            requested = self.index._scope(spec.scope)[1]
            for root,catalog in catalogs.items():
                scope = os.path.normcase(root)
                try:
                    inside = os.path.commonpath([scope,requested]) == scope
                except ValueError:
                    inside = False
                if inside:
                    if expected_generation is not None:
                        raise EverythingError("snapshot_changed","Global cursor is not a scoped cursor")
                    return catalog.query(spec,cancel,expected_scanned_at=expected_scanned_at,asset_keys=asset_keys)
            raise EverythingError("unreadable_scope","No available catalog contains the requested path")
        if expected_scanned_at is not None:
            raise EverythingError("snapshot_changed","Scoped cursor is not a global cursor")
        identities = self._identities(catalogs)
        page = self.index.search(spec,catalog_roots=identities,expected_generation=expected_generation,asset_keys=asset_keys,cancel=cancel)
        if cancel.is_set():
            raise EverythingError("cancelled","Search cancelled")
        if self._identities(catalogs) != identities:
            raise EverythingError("refresh_required","Catalog volume changed during search")
        return page
