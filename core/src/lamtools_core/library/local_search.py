"""Bounded, metadata-only search when the optional Windows index is unavailable.

user:“这个everything依赖，你重做一下，让它更稳定一些”+(没有索引时，优先查常用位置，
明确标注未查完的范围。不开文件，不跟随链接、不下载工具、不另建全盘索引。)
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import fnmatch
import os
from pathlib import Path
import re
import stat
import threading
import time

from .everything import EverythingError, FileHit, KIND_EXTENSIONS, SearchSpec
from .identity import normalize_path

MAX_ENTRIES = 40_000
MAX_MATCHES = 2_000
MAX_DIRECTORIES = 5_000
TIME_BUDGET = 1.2
_WORKERS = threading.BoundedSemaphore(2)


@dataclass
class Result:
    hits: list[FileHit]
    exact: bool
    notice: str
    inspected: int
    skipped: int


def default_roots(recent: bool) -> list[str]:
    home = Path.home()
    roots = [str(home / d) for d in ("Desktop", "Downloads", "Documents", "Pictures", "Videos", "Music")
             if (home / d).is_dir()]
    if recent and roots:
        return roots
    roots.append(str(home))
    # Don't wake optical drives, removable storage or disconnected network mounts.
    if not recent and os.name == "nt":
        from ctypes import windll
        drives = windll.kernel32.GetLogicalDrives()
        for n in range(26):
            drive = f"{chr(65 + n)}:\\"
            if drives & (1 << n) and windll.kernel32.GetDriveTypeW(drive) == 3:
                roots.append(drive)
    return roots


@dataclass(frozen=True)
class SearchFilters:
    required: list[set[str]]
    low: int | None
    high: int | None
    dm: date | None
    dc: date | None
    words: list[tuple[str, bool, bool]]


def parse_filters(spec: SearchSpec) -> SearchFilters:
    # Subset exposed by LocalFilesView. Never return a false zero or a broader
    # result for an expression whose meaning requires the index.
    def unsupported():
        raise EverythingError("unsupported_expression", "内置搜索不支持这条表达式，请用文件名或筛选条件搜索。")

    if spec.regex or len(spec.query) > 1024 or "|" in spec.query or spec.query.startswith("!"):
        unsupported()
    if spec.query.count('"') % 2:
        raise EverythingError("invalid_query", "搜索词中的双引号没有闭合")
    terms = re.findall(r'(?:[^\s"]+|"[^"]*")+', spec.query)
    extensions = set(spec.extensions)
    for kind in spec.file_kinds:
        extensions.update(KIND_EXTENSIONS[kind])
    required = [extensions] if extensions and not spec.folders_only else []
    low, high = spec.size_min, spec.size_max
    modified, created = spec.modified_within_days, spec.created_within_days
    words = []
    for term in terms:
        term = term.replace('"', '')
        size = re.fullmatch(r"size:(>=?|<=?|=)?(\d{1,15})([kmgt]?)b?", term, re.I)
        days = re.fullmatch(r"dm:(\d{1,5})days?", term, re.I)
        if size:
            op, number, unit = size.groups()
            value = int(number) * 1024 ** " kmgt".find(unit.lower() or " ")
            if op in {">", ">=", None, "="}:
                low = max(low or 0, value + int(op == ">"))
            if op in {"<", "<=", None, "="}:
                high = min(high if high is not None else value, value - int(op == "<"))
        elif days and int(days[1]):
            modified = min(modified or int(days[1]), int(days[1]))
        elif term.lower().startswith("ext:") and term[4:]:
            required.append(set(term[4:].lower().split(";")))
        elif (re.match(r"^[\w-]+:", term) and not re.match(r"^[a-zA-Z]:[\\/]", term)) or any(c in term for c in "<>") or term.startswith("!"):
            unsupported()
        elif term:
            words.append((term if spec.case_sensitive else term.casefold(),
                          "*" in term or "?" in term, spec.match_path or "\\" in term or "/" in term))
    today = date.today()
    dm = today - timedelta(days=modified) if modified else None
    dc = today - timedelta(days=created) if created else None

    return SearchFilters(required, low, high, dm, dc, words)


def _predicate(spec: SearchSpec):
    filters = parse_filters(spec)
    required, low, high, dm, dc, words = (
        filters.required, filters.low, filters.high, filters.dm, filters.dc, filters.words
    )

    def matches(entry: os.DirEntry, info: os.stat_result, folder: bool, ext: str) -> bool:
        if spec.folders_only and not folder:
            return False
        if required and (folder or not all(ext in group for group in required)):
            return False
        if low is not None and (folder or info.st_size < low):
            return False
        if high is not None and (folder or info.st_size > high):
            return False
        for word, pattern, path in words:
            text = entry.path if path else entry.name
            if not spec.case_sensitive:
                text = text.casefold()
            if path:
                text = text.replace("\\", "/")
                word = word.replace("\\", "/")
            if not (fnmatch.fnmatchcase(text, word) if pattern else word in text):
                return False
        if dm and datetime.fromtimestamp(info.st_mtime).date() < dm:
            return False
        return not dc or datetime.fromtimestamp(info.st_ctime).date() >= dc
    return matches


def _linked(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def scan(spec: SearchSpec, cancel: threading.Event, *, recent: bool = False) -> Result:
    if not _WORKERS.acquire(blocking=False):
        raise EverythingError("search_busy", "本机搜索繁忙，请稍后再试。")
    try:
        return _walk(spec, cancel, recent)
    finally:
        _WORKERS.release()


def _walk(spec: SearchSpec, cancel: threading.Event, recent: bool) -> Result:
    deadline = time.monotonic() + (0.45 if recent else TIME_BUDGET)
    matches = _predicate(spec)
    scope = normalize_path(spec.scope) if spec.scope else ""
    queue = deque([scope] if scope else default_roots(recent))
    seen = {os.path.normcase(p) for p in queue}
    hits: list[FileHit] = []
    inspected = skipped = opened = 0
    limited = False

    def stop() -> bool:
        if cancel.is_set():
            raise EverythingError("cancelled", "搜索已停止")
        return inspected >= MAX_ENTRIES or len(hits) >= MAX_MATCHES or time.monotonic() >= deadline

    while queue and not stop():
        folder = queue.popleft()
        try:
            if _linked(os.stat(folder, follow_symlinks=False)):
                skipped += 1
                continue
            with os.scandir(folder) as entries:
                opened += 1
                for entry in entries:
                    if stop():
                        limited = True
                        break
                    inspected += 1
                    try:
                        info = entry.stat(follow_symlinks=False)
                        if _linked(info):
                            skipped += 1
                            continue
                        is_dir = stat.S_ISDIR(info.st_mode)
                        if is_dir:
                            key = os.path.normcase(entry.path)
                            if len(seen) >= MAX_DIRECTORIES:
                                limited = True
                            elif key not in seen:
                                queue.append(entry.path)
                                seen.add(key)
                        ext = "" if is_dir else os.path.splitext(entry.name)[1][1:].lower()
                        if matches(entry, info, is_dir, ext):
                            hits.append(FileHit(
                                entry.path, entry.name, folder, ext, 0 if is_dir else info.st_size,
                                datetime.fromtimestamp(info.st_mtime).isoformat(timespec="seconds"),
                                datetime.fromtimestamp(info.st_ctime).isoformat(timespec="seconds"),
                                "D" if is_dir else "", is_dir,
                            ))
                    except (OSError, OverflowError, ValueError):
                        skipped += 1
        except OSError:
            skipped += 1
    if not opened:
        raise EverythingError("unreadable_scope", "无法读取搜索位置，请检查目录是否存在及访问权限。")
    sort_key = {
        "date_modified": "modified_at", "date_created": "created_at", "size": "size", "path": "directory",
    }.get(spec.sort, "name")
    def order(hit: FileHit):
        value = getattr(hit, sort_key)
        return (value.casefold() if isinstance(value, str) else value, hit.path.casefold())
    hits.sort(key=order, reverse=spec.descending)
    exact = bool(scope) and not (limited or skipped or queue)
    if exact:
        notice = "内置搜索 · 已查完指定目录"
    elif recent:
        notice = "内置搜索 · 仅显示常用位置的部分近期文件"
    elif scope:
        notice = "内置搜索 · 仅查到指定目录的部分内容，可缩小范围再搜"
    else:
        notice = "内置搜索 · 仅搜索了部分本机位置，可在筛选中指定目录"
    return Result(hits, exact, notice, inspected, skipped)
