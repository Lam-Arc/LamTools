"""Library 文件服务：搜索、浏览、预览、资产与集合的统一入口。

user:“搜索结果、目录浏览和收藏集合调用同一套预览能力”“全盘文件与收藏资产
共用一套界面和文件身份关系”+(前端、助手、RPC 都走这里：一次搜索把 Everything
结果与资产账本按文件身份合并；一次资产操作只改账本，不动文件；一次文件操作
直接作用于原文件，并同步它对应的资产身份)。
"""

from __future__ import annotations

import asyncio
import base64
from collections import OrderedDict
import codecs
import csv
from dataclasses import asdict, replace
from datetime import datetime
import hashlib
import hmac
import io
import json
from itertools import islice
import mimetypes
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import tarfile
import time
from typing import Any, Iterable
from zipfile import BadZipFile, ZipFile

from . import local_search
from .duplicates import find_duplicate_groups
from .everything import (
    EverythingError,
    EverythingProvider,
    FileHit,
    KIND_EXTENSIONS,
    SearchSpec,
    compile_query,
    install_es,
)
from .file_inventory import TrackedInventory
from .progressive_inventory import LocalCatalogs
from .file_ops import operate as operate_files
from .file_ops import open_with_system, reveal_in_explorer
from .identity import identity_for, normalize_path, path_key
from .native_icons import ICON_EXTENSIONS, read_native_icon
from .notes import MarkdownVault
from .office import OfficePreview, open_office_editor
from .store import FileAssetStore, asset_matches_identity, asset_to_dict, read_identities

_KIND_BY_EXT: dict[str, str] = {}
for _kind, _exts in KIND_EXTENSIONS.items():
    for _ext in _exts:
        _KIND_BY_EXT[_ext] = _kind

_TEXT_EXTENSIONS = {
    "txt", "md", "markdown", "json", "jsonc", "yaml", "yml", "toml", "ini", "cfg", "conf",
    "log", "csv", "tsv", "xml", "html", "htm", "css", "scss", "less", "js", "jsx", "ts",
    "tsx", "vue", "py", "rs", "go", "java", "kt", "c", "h", "cpp", "hpp", "cs", "rb",
    "php", "sh", "ps1", "bat", "cmd", "sql", "lua", "r", "swift", "dart", "gradle",
}

_MAX_TEXT_BYTES = 500_000
_MAX_THUMBS = 48
_THUMB_CACHE_BYTES = 48 * 1024 * 1024
# Bound the work of each interactive Library request, not the whole result set.
_SEARCH_BATCH_SIZE = 500
_SEARCH_BATCH_BUDGET = 2


def _invalid_search_cursor() -> dict[str, Any]:
    return {"items": [], "total": None, "has_more": False, "error": {
        "code": "invalid_search_cursor", "message": "搜索条件有变化，请重新搜索。",
    }}


def kind_of(path: str, *, is_dir: bool = False) -> str:
    if is_dir:
        return "folder"
    suffix = Path(path).suffix.lstrip(".").lower()
    if suffix in _KIND_BY_EXT:
        return _KIND_BY_EXT[suffix]
    if suffix == "pdf":
        return "document"
    if suffix in _TEXT_EXTENSIONS:
        return "document"
    return "other"


def _parse_spec(payload: dict[str, Any]) -> SearchSpec:
    kinds = payload.get("kinds")
    if kinds is None:
        single = str(payload.get("kind") or "").strip()
        kinds = [single] if single and single != "all" else []
    if isinstance(kinds, str):
        kinds = [kinds]
    extensions = payload.get("extensions") or []
    if isinstance(extensions, str):
        extensions = [extensions]
    return SearchSpec(
        query=str(payload.get("query") or payload.get("q") or ""),
        kinds=[str(item) for item in kinds if str(item).strip()],
        extensions=[str(item) for item in extensions if str(item).strip()],
        scope=str(payload.get("scope") or ""),
        size_min=payload.get("size_min"),
        size_max=payload.get("size_max"),
        modified_within_days=payload.get("modified_within_days"),
        created_within_days=payload.get("created_within_days"),
        sort=str(payload.get("sort") or "relevance"),
        descending=bool(payload.get("descending")),
        offset=int(payload.get("offset") or 0),
        limit=int(payload.get("limit") or 60),
        match_path=bool(payload.get("match_path")),
        regex=bool(payload.get("regex")),
        case_sensitive=bool(payload.get("case_sensitive")),
    )


def _asset_summary(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    data = asset_to_dict(row) if not isinstance(row, dict) else row
    return {
        "asset_id": data.get("asset_id", ""),
        "display_name": data.get("display_name", ""),
        "favorite": bool(data.get("favorite")),
        "rating": int(data.get("rating") or 0),
        "tags": list(data.get("tags") or []),
        "note": data.get("note", ""),
        "missing": bool(data.get("missing")),
    }


def _fallback_hit(path: str) -> dict[str, Any]:
    try:
        stat = os.stat(path)
        is_dir = os.path.isdir(path)
    except OSError:
        return {
            "path": path,
            "name": Path(path).name,
            "directory": str(Path(path).parent),
            "extension": Path(path).suffix.lstrip(".").lower(),
            "size": 0,
            "modified_at": "",
            "created_at": "",
            "is_dir": False,
            "missing": True,
            "kind": kind_of(path),
        }
    return {
        "path": path,
        "name": Path(path).name,
        "directory": str(Path(path).parent),
        "extension": "" if is_dir else Path(path).suffix.lstrip(".").lower(),
        "size": int(stat.st_size),
        "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        "created_at": datetime.fromtimestamp(stat.st_ctime).isoformat(timespec="seconds"),
        "is_dir": is_dir,
        "missing": False,
        "kind": kind_of(path, is_dir=is_dir),
    }


class LibraryFileService:
    """Everything + 文件系统 + 资产账本的组合服务（本机全局）。"""

    def __init__(self, store: FileAssetStore, provider: EverythingProvider, *,
                 inventory_path: Path | None = None,
                 catalog_roots: tuple[str, ...] | None = None) -> None:
        self.store = store
        self.provider = provider
        self.inventory = TrackedInventory(inventory_path) if inventory_path is not None else None
        if catalog_roots is not None and inventory_path is None:
            raise ValueError("Native catalog requires its own data directory")
        self.catalog_roots = catalog_roots
        self.catalog_path = inventory_path.with_name("catalog.db") if inventory_path is not None else None
        self.catalog: LocalCatalogs | None = None
        self._catalog_lock = asyncio.Lock()
        self._search_cursor_key = secrets.token_bytes(32)
        self._active_searches: dict[str, threading.Event] = {}
        self._local_pages: OrderedDict[str, tuple[float, bytes, int, local_search.Result, str]] = OrderedDict()
        self._index_retry_at = 0.0
        self._index_failure = ""
        self._thumb_cache: OrderedDict[str, tuple[float, str, bytes]] = OrderedDict()
        self._thumb_bytes = 0
        self._thumb_lock = threading.Lock()
        self._engine_install: asyncio.Task[dict[str, Any]] | None = None
        self._siblings_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self.notes = MarkdownVault()
        self.office = OfficePreview()
        self._note_write_lock = asyncio.Lock()

    # -- engine --------------------------------------------------------
    async def _resume_catalog(self) -> None:
        # An existing independent catalog DB is the durable activation marker.
        # Lazy resume on first Library request, not Core startup.
        if self.catalog_roots is not None and self.catalog is None and self.catalog_path.is_file():
            await self.start_engine()

    async def status(self, *, refresh: bool = False) -> dict[str, Any]:
        if self.catalog_roots is not None:
            # Native mode never probes, launches or downloads Everything.
            await self._resume_catalog()
            catalog = self.catalog
            states = await asyncio.to_thread(catalog.progress) if catalog else {}
            workers = catalog.worker_state() if catalog else {}
            ready = bool(states) and all(p and p.finished and not p.stale and p.coverage.complete
                                         and workers[root][0] and not workers[root][1]
                                         for root, p in states.items())
            building = any(workers[root][0] and (workers[root][1] or (p and (not p.finished or p.stale)))
                           for root, p in states.items())
            state = "ready" if ready else ("indexing" if building else "partial" if catalog else "not_running")
            messages = {"ready":"本机索引已就绪","indexing":"正在建立或更新本机索引，可先搜索已建立部分",
                        "partial":"部分位置暂不可访问，已有索引仍可搜索","not_running":"全盘搜索尚未启用"}
            if state == "partial" and any(failure and not running for running, failure in workers.values()):
                messages[state] = "\u90e8\u5206\u7d22\u5f15\u5df2\u505c\u6b62\uff0c\u53ef\u91cd\u8bd5\uff1b\u5df2\u5efa\u7acb\u7684\u7ed3\u679c\u4ecd\u53ef\u67e5\u770b"
            elif state == "indexing" and any(failure for running, failure in workers.values() if running):
                messages[state] = "\u90e8\u5206\u7d22\u5f15\u6682\u65f6\u4e2d\u65ad\uff0c\u6b63\u5728\u81ea\u52a8\u91cd\u8bd5"
            return {
                "engine": "native", "state": state, "available": catalog is not None,
                "can_start": True, "bundled_setup": True, "search_available": True,
                "message": messages[state],
                "indexed_items": sum(p.coverage.count for p in states.values() if p),
                "roots": [{"path": root, "coverage": asdict(p.coverage) if p else None,
                           "pending_directories": p.pending if p else None,
                           "stale": p.stale if p else True,
                           "finished": p.finished if p else False,
                           "worker_running": workers[root][0], "failure": workers[root][1]} for root,p in states.items()],
                "asset_count": await self.store.count(),
                "collections": len(await self.store.list_collections()),
            }
        if refresh:
            self.provider.refresh()
            self._index_retry_at = 0.0
        try:
            payload = await asyncio.to_thread(self.provider.status)
        except EverythingError as exc:
            payload = {"state": exc.code, "available": False, "message": str(exc)}
        payload["search_available"] = True
        payload["asset_count"] = await self.store.count()
        payload["collections"] = len(await self.store.list_collections())
        return payload

    async def start_engine(self) -> dict[str, bool]:
        if self.catalog_roots is not None:
            async with self._catalog_lock:
                if self.catalog is None:
                    self.catalog = await asyncio.to_thread(LocalCatalogs, self.catalog_path,
                                                           list(self.catalog_roots))
                await asyncio.to_thread(self.catalog.start)
            return {"started": True}
        await asyncio.to_thread(self.provider.start_engine)
        return {"started": True}

    async def install_engine(self) -> dict[str, Any]:
        """用户点「下载查询工具」时安装官方 ES；不静默、不装服务。"""
        # user:“修”+(多个请求共享一次安装，等待方断线也不会取消后台安装)。
        if self.catalog_roots is not None:
            await self.start_engine()
            return {"installation": {"engine": "native", "started": True}, "status": await self.status()}
        task = self._engine_install
        if task is None or task.done():
            task = asyncio.create_task(self._install_engine(), name="library-everything-install")
            self._engine_install = task
            task.add_done_callback(self._finish_engine_install)
        return await asyncio.shield(task)

    def _finish_engine_install(self, task: asyncio.Task[dict[str, Any]]) -> None:
        if self._engine_install is task:
            self._engine_install = None
        if not task.cancelled():
            task.exception()  # The last waiter may have disconnected.

    async def _install_engine(self) -> dict[str, Any]:
        installation = await asyncio.to_thread(install_es, self.provider.es_install_dir())
        self.provider.refresh()
        status = await self.status()
        return {"installation": installation, "status": status}

    async def close(self) -> None:
        async with self._catalog_lock:
            if self.catalog is not None:
                await asyncio.to_thread(self.catalog.close)
            if self.inventory is not None:
                await asyncio.to_thread(self.inventory.close)

    # -- search --------------------------------------------------------
    async def search(self, payload: dict[str, Any]) -> dict[str, Any]:
        spec = _parse_spec(payload).normalized()
        only_assets = bool(payload.get("only_assets")) or spec.scope == "assets"
        tags = [str(item) for item in (payload.get("tags") or []) if str(item).strip()]
        rating_min = int(payload.get("rating_min") or 0)
        favorite_only = bool(payload.get("favorite_only"))
        asset_filters = bool(tags or rating_min or favorite_only)

        has_fs_conditions = _has_file_conditions(spec)
        cursor = payload.get("cursor")
        resumable = payload.get("resumable") is True
        local_cursor = resumable and isinstance(cursor, str) and cursor.startswith(("local:", "inventory:", "catalog:"))
        if resumable and cursor is not None and (only_assets or (not local_cursor and (not has_fs_conditions or not asset_filters))):
            return _invalid_search_cursor()
        if only_assets or (asset_filters and not has_fs_conditions):
            assets = await self._filter_assets(
                query=spec.query,
                kinds=spec.kinds,
                tags=tags,
                rating_min=rating_min,
                favorite_only=favorite_only,
                sort=spec.sort,
                descending=spec.descending,
                offset=spec.offset,
                limit=spec.limit,
                refresh=bool(payload.get("refresh")),
            )
            return {
                "items": [_asset_as_item(item) for item in assets["items"]],
                "total": assets["total"],
                "offset": spec.offset,
                "limit": spec.limit,
                "elapsed_ms": assets["elapsed_ms"],
                "query": "",
                "source": "assets",
                "total_exact": True,
            }

        if not has_fs_conditions:
            # 空搜索首页展示最近变更，而不是把整盘按名字倒出来。
            spec = replace(
                spec,
                modified_within_days=7,
                sort="date_modified",
                descending=True,
                limit=spec.limit,
            )
        try:
            return await self._route_search(
                spec, tags, rating_min, favorite_only, resumable=resumable, cursor=cursor,
                recent=not has_fs_conditions, search_id=payload.get("search_id"),
            )
        except EverythingError as exc:
            return {
                "items": [],
                "total": None,
                "offset": spec.offset,
                "limit": spec.limit,
                "elapsed_ms": 0,
                "query": compile_query(spec),
                "source": "local" if self.catalog_roots is not None or exc.code in {
                    "unreadable_scope", "local_timeout", "unsupported_expression", "search_busy",
                } else "everything",
                "error": exc.to_dict(),
            }

    # user:“这个everything依赖，你重做一下，让它更稳定一些”+(可选索引故障不阻断本机检索。)
    async def cancel_search(self, search_id: object) -> dict[str, bool]:
        event = self._active_searches.get(str(search_id or ""))
        if event:
            event.set()
        return {"cancelled": event is not None}

    async def _route_search(
        self, spec: SearchSpec, tags: list[str], rating_min: int, favorite_only: bool,
        *, resumable: bool, cursor: object, recent: bool, search_id: object,
    ) -> dict[str, Any]:
        started = time.monotonic()
        key = str(search_id or "")
        cancel = threading.Event()
        if key:
            await self.cancel_search(key)
            self._active_searches[key] = cancel
        try:
            local_cursor = isinstance(cursor, str) and cursor.startswith("local:")
            inventory_cursor = isinstance(cursor, str) and cursor.startswith("inventory:")
            catalog_cursor = isinstance(cursor, str) and cursor.startswith("catalog:")
            reason = ""
            if self.catalog_roots is not None:
                await self._resume_catalog()
                inside = not spec.scope
                if spec.scope and os.path.isabs(spec.scope):
                    requested = os.path.normcase(normalize_path(spec.scope))
                    for root in self.catalog_roots:
                        try:
                            base = os.path.normcase(normalize_path(root))
                            inside |= os.path.commonpath([base, requested]) == base
                        except ValueError:
                            continue
                if catalog_cursor and (not inside or self.catalog is None):
                    return _invalid_search_cursor()
                if inside and not (local_cursor or inventory_cursor):
                    if self.catalog is None and not spec.scope:
                        raise EverythingError("index_not_started", "全盘索引尚未启用，请先启用本机索引。")
                    if self.catalog is not None:
                        return await self._search_catalog(spec,tags,rating_min,favorite_only,
                                                          cancel,cursor,resumable,started)
                reason = "outside_catalog" if self.catalog else "index_not_started"
            elif catalog_cursor:
                return _invalid_search_cursor()
            elif not (local_cursor or inventory_cursor):
                try:
                    if started < self._index_retry_at:
                        raise EverythingError(self._index_failure, "索引暂不可用")
                    return await self._search_files(
                        spec, tags, rating_min, favorite_only, resumable=resumable, cursor=cursor, cancel=cancel,
                    )
                except EverythingError as exc:
                    if exc.code not in {"missing_cli", "not_installed", "not_running", "launch_failed",
                                        "timeout", "incompatible", "query_failed", "bad_export"}:
                        raise
                    reason = exc.code
                    if reason in {"timeout", "not_running", "launch_failed"} and started >= self._index_retry_at:
                        self._index_failure = reason
                        self._index_retry_at = time.monotonic() + 5
                    if cancel.is_set():
                        raise EverythingError("cancelled", "搜索已停止")
                    # Never splice a new source into an existing indexed result.
                    if resumable and (spec.offset or cursor):
                        return _invalid_search_cursor()
            scope = self._cursor_scope(spec, tags, rating_min, favorite_only)
            eligible = self.inventory is not None and os.name == "nt" and os.path.isabs(spec.scope) and not (
                tags or rating_min or favorite_only or local_cursor or spec.scope.startswith(("\\", "//")))
            if eligible:
                # Never index our own database: SQLite writes would continuously
                # invalidate a scope containing it. Ordinary bounded search remains.
                try:
                    eligible = os.path.commonpath([os.path.normcase(normalize_path(spec.scope)),
                        os.path.normcase(str(self.inventory.path.resolve()))]) != os.path.normcase(normalize_path(spec.scope))
                except ValueError:
                    # Different drive roots cannot contain one another.
                    pass
                except OSError:
                    eligible = False
            if inventory_cursor and not eligible:
                return _invalid_search_cursor()
            if eligible:
                try:
                    return await self._search_inventory(spec, cancel, scope, cursor, resumable, started, reason)
                except EverythingError as exc:
                    if exc.code in {"cancelled", "local_timeout"}:
                        raise
                    if exc.code == "snapshot_changed" or inventory_cursor:
                        return _invalid_search_cursor()
                    if exc.code not in {"search_busy", "unreadable_scope"}:
                        raise
                except (OSError, sqlite3.Error, ValueError):
                    if inventory_cursor:
                        return _invalid_search_cursor()
                    # Unavailable native storage is optional; retain the live
                    # bounded fallback rather than failing the Library.
            now = time.monotonic()
            while self._local_pages and next(iter(self._local_pages.values()))[0] < now:
                self._local_pages.popitem(last=False)
            if local_cursor:
                snapshot = self._local_pages.get(cursor)
                if not snapshot or snapshot[1] != scope or snapshot[2] != spec.offset:
                    return _invalid_search_cursor()
                _, _, _, result, reason = snapshot
            else:
                try:
                    result = await asyncio.wait_for(
                        asyncio.to_thread(local_search.scan, spec, cancel, recent=recent),
                        timeout=local_search.TIME_BUDGET + 0.6,
                    )
                except TimeoutError as exc:
                    raise EverythingError("local_timeout", "读取搜索位置超时，请选择其他目录。") from exc
                if tags or rating_min or favorite_only:
                    matching = []
                    for i in range(0, len(result.hits), _SEARCH_BATCH_SIZE):
                        if cancel.is_set():
                            raise EverythingError("cancelled", "搜索已停止")
                        batch = result.hits[i:i + _SEARCH_BATCH_SIZE]
                        assets = await self.store.assets_for_paths([hit.path for hit in batch])
                        matching.extend(hit for hit in batch
                                        if _matches_asset_filters(assets.get(hit.path), tags, rating_min, favorite_only))
                    result.hits = matching
            end = spec.offset + spec.limit
            hits = result.hits[spec.offset:end]
            assets = await self.store.assets_for_paths([hit.path for hit in hits])
            if cancel.is_set():
                raise EverythingError("cancelled", "搜索已停止")
            more = end < len(result.hits)
            following = None
            if resumable and more:
                # Retain only the bounded sorted snapshot, never a live directory handle.
                following = "local:" + secrets.token_urlsafe(20)
                if local_cursor:
                    self._local_pages.pop(cursor, None)
                self._local_pages[following] = (time.monotonic() + 90, scope, end, result, reason)
                while len(self._local_pages) > 4:
                    self._local_pages.popitem(last=False)
            elif local_cursor:
                self._local_pages.pop(cursor, None)
            return {
                "items": [{**hit_to_item(hit, assets.get(hit.path)), "missing": False} for hit in hits],
                "source": "local", "index_error": reason, "search_notice": result.notice,
                "inspected": result.inspected, "skipped": result.skipped,
                "total": len(result.hits) if result.exact else None, "total_exact": result.exact,
                "has_more": more, "cursor": following, "limit": spec.limit, "offset": spec.offset,
                "query": compile_query(spec), "elapsed_ms": round((time.monotonic() - started) * 1000),
            }
        finally:
            cancel.set()
            if key and self._active_searches.get(key) is cancel:
                self._active_searches.pop(key, None)

    async def _search_catalog(
        self, spec: SearchSpec, tags: list[str], rating_min: int, favorite_only: bool,
        cancel: threading.Event, cursor: object, resumable: bool, started: float,
    ) -> dict[str, Any]:
        catalog = self.catalog
        assert catalog is not None
        scope = self._cursor_scope(spec,tags,rating_min,favorite_only)
        filtered = bool(tags or rating_min or favorite_only)
        asset_keys = await self.store.matching_catalog_keys(tags,rating_min,favorite_only) if filtered else None
        if filtered:
            # The cursor's raw offset is meaningful only for the same set of
            # matching ledger identities and the same index generation.
            scope += b"|asset_keys:" + hashlib.sha256(json.dumps(asset_keys).encode("utf8")).digest()
        stamp = None
        raw_offset = 0 if filtered else spec.offset
        matches = 0
        if cursor is not None:
            try:
                prefix, stamp, raw, matched, offset, sig = str(cursor).split(":")
                state = f"{stamp}:{raw}:{matched}:{offset}".encode("ascii")
                raw_offset,matches = int(raw),int(matched)
                if prefix != "catalog" or int(offset) != spec.offset or not 0 <= matches <= raw_offset or not hmac.compare_digest(
                        sig,hmac.digest(self._search_cursor_key,scope+state,"sha256").hex()):
                    return _invalid_search_cursor()
            except (ValueError,UnicodeError):
                return _invalid_search_cursor()
        elif resumable and spec.offset:
            return _invalid_search_cursor()
        items = []
        batches = 0
        can_match = not filtered or (bool(asset_keys[0]) if asset_keys is not None else
                                     await self.store.has_matching_search_metadata(tags,rating_min,favorite_only))
        while True:
            if cancel.is_set():
                raise EverythingError("cancelled","搜索已停止")
            try:
                page = await asyncio.wait_for(asyncio.to_thread(
                    catalog.query,replace(spec,offset=raw_offset,limit=_SEARCH_BATCH_SIZE if filtered else spec.limit),
                    cancel,expected_generation=stamp if not spec.scope else None,
                    expected_scanned_at=float.fromhex(stamp) if stamp is not None and spec.scope else None,
                    asset_keys=asset_keys,
                ),timeout=local_search.TIME_BUDGET+.6)
            except TimeoutError as exc:
                cancel.set()
                raise EverythingError("local_timeout","读取本机索引超时，请稍后重试或缩小目录范围。") from exc
            except EverythingError as exc:
                if exc.code == "snapshot_changed" or (cursor is not None and exc.code == "refresh_required"):
                    return _invalid_search_cursor()
                raise
            coverage = page.coverage
            if coverage is None:
                raise EverythingError("unreadable_scope","本机索引尚未建立")
            stamp = page.generation if not spec.scope else coverage.scanned_at.hex()
            candidates = page.snapshot_total if page.candidate_total is None else page.candidate_total
            if not can_match:
                raw_offset = candidates
                break
            assets = await self.store.assets_for_paths([hit.path for hit in page.items])
            if cancel.is_set():
                raise EverythingError("cancelled","搜索已停止")
            batches += 1
            for hit in page.items:
                raw_offset += 1
                asset = assets.get(hit.path)
                if filtered and not _matches_asset_filters(asset,tags,rating_min,favorite_only):
                    continue
                if not filtered or matches >= spec.offset:
                    items.append(hit_to_item(hit,asset))
                matches += 1
                if len(items) >= spec.limit:
                    break
            more = raw_offset < candidates
            if not more or len(items) >= spec.limit or (resumable and batches >= _SEARCH_BATCH_BUDGET):
                break
            if not resumable and time.monotonic()-started > local_search.TIME_BUDGET:
                raise EverythingError("search_busy","资产筛选尚未完成，请使用可续页搜索或缩小范围。")
        more = raw_offset < candidates
        present = await asyncio.to_thread(lambda: {item["path"]:os.path.exists(item["path"]) for item in items})
        if cancel.is_set():
            raise EverythingError("cancelled","搜索已停止")
        for item in items:
            item["missing"] = not present[item["path"]]
        following = None
        if resumable and more:
            state = f"{stamp}:{raw_offset}:{matches}:{spec.offset+len(items)}"
            sig = hmac.digest(self._search_cursor_key,scope+state.encode("ascii"),"sha256").hex()
            following = f"catalog:{state}:{sig}"
        notice = ("本机索引 · 部分位置不可访问" if page.unavailable_roots else
                  "本机索引 · 正在更新" if page.stale else
                  "本机索引 · 正在建立" if page.pending_directories else
                  "本机索引 · 部分位置不可访问或已略过" if not coverage.complete else "")
        exact = coverage.complete and not page.stale and (not filtered or not more)
        return {
            "items":items,"source":"local","engine":"native","search_notice":notice,
            "coverage":{**asdict(coverage),"pending_directories":page.pending_directories,"stale":page.stale,
                        "unavailable_roots":list(page.unavailable_roots)},
            "snapshot_total":page.snapshot_total,"total":(matches if filtered else page.snapshot_total) if exact else None,
            "total_exact":exact,"has_more":more,"cursor":following,
            "scan_pending":bool(filtered and more and len(items)<spec.limit),
            "limit":spec.limit,"offset":spec.offset,"query":compile_query(spec),
            "elapsed_ms":round((time.monotonic()-started)*1000),
        }

    async def _search_inventory(
        self, spec: SearchSpec, cancel: threading.Event, scope: bytes,
        cursor: object, resumable: bool, started: float, reason: str,
    ) -> dict[str, Any]:
        expected = None
        if cursor is not None:
            try:
                prefix, stamp, offset, signature = str(cursor).split(":")
                state = f"{stamp}:{offset}".encode("ascii")
                if prefix != "inventory" or int(offset) != spec.offset or not hmac.compare_digest(
                    signature, hmac.digest(self._search_cursor_key, scope + state, "sha256").hex()
                ):
                    return _invalid_search_cursor()
                expected = float.fromhex(stamp)
            except (ValueError, UnicodeError):
                return _invalid_search_cursor()
        elif resumable and spec.offset:
            return _invalid_search_cursor()
        try:
            page = await asyncio.wait_for(
                asyncio.to_thread(self.inventory.query, spec, cancel, expected_scanned_at=expected),
                timeout=local_search.TIME_BUDGET + 0.6,
            )
        except TimeoutError as exc:
            # Blocking Windows I/O cannot always be cancelled immediately, but
            # the interactive request must return. The worker observes cancel
            # and rolls back before its next commit. Do not launch a second scan.
            cancel.set()
            raise EverythingError("local_timeout", "读取本机索引超时，请稍后重试或缩小目录范围。") from exc
        coverage = page.coverage
        if coverage is None:
            raise EverythingError("unreadable_scope", "本机索引尚未建立")
        if cancel.is_set():
            raise EverythingError("cancelled", "搜索已停止")
        assets = await self.store.assets_for_paths([hit.path for hit in page.items])
        present = await asyncio.to_thread(lambda: {hit.path: os.path.exists(hit.path) for hit in page.items})
        if cancel.is_set():
            raise EverythingError("cancelled", "搜索已停止")
        end = spec.offset + len(page.items)
        more = end < page.snapshot_total
        following = None
        if resumable and more:
            state = f"{coverage.scanned_at.hex()}:{end}"
            signature = hmac.digest(self._search_cursor_key, scope + state.encode("ascii"), "sha256").hex()
            following = f"inventory:{state}:{signature}"
        notice = "本机索引 · 目录快照" if coverage.complete else "本机索引 · 仅部分目录快照"
        progress = {}
        if page.pending_directories is not None:
            progress = {"pending_directories": page.pending_directories, "stale": page.stale}
            if page.stale:
                notice = "本机索引 · 历史快照，待更新"
            elif page.pending_directories:
                notice = "本机索引 · 正在建立"
            elif not coverage.complete:
                notice = "本机索引 · 部分位置不可访问或已略过"
        return {
            "items": [{**hit_to_item(hit, assets.get(hit.path)), "missing": not present[hit.path]}
                      for hit in page.items],
            "source": "local", "index_error": reason,
            "search_notice": notice,
            "coverage": {**asdict(coverage), **progress}, "snapshot_total": page.snapshot_total,
            "total": None, "total_exact": False,
            "has_more": more, "cursor": following, "limit": spec.limit, "offset": spec.offset,
            "query": compile_query(spec), "elapsed_ms": round((time.monotonic() - started) * 1000),
        }

    def _cursor_scope(
        self, spec: SearchSpec, tags: list[str], rating_min: int, favorite_only: bool,
    ) -> bytes:
        # Bind filters, exact ordering and the resolved date cutoffs, but allow the
        # UI to request only the remaining slots in the same visible page.
        raw = json.dumps(
            [asdict(replace(spec, offset=0, limit=0)), compile_query(spec), sorted(set(tags)), rating_min, favorite_only],
            separators=(",", ":"), sort_keys=True,
        ).encode()
        return hashlib.sha256(raw).digest()

    def _encode_cursor(self, scope: bytes, raw_offset: int, matches: int, next_offset: int) -> str:
        state = f"{raw_offset}:{matches}:{next_offset}".encode("ascii")
        sig = hmac.digest(self._search_cursor_key, scope + state, "sha256").hex().encode("ascii")
        return base64.urlsafe_b64encode(state + b":" + sig).decode("ascii")

    def _decode_cursor(self, scope: bytes, cursor: object, offset: int) -> tuple[int, int]:
        if not isinstance(cursor, str) or not 8 < len(cursor) <= 192:
            raise ValueError("invalid cursor")
        value = base64.b64decode(cursor, altchars=b"-_", validate=True)
        state, sig = value.rsplit(b":", 1)
        expected = hmac.digest(self._search_cursor_key, scope + state, "sha256").hex().encode("ascii")
        if not hmac.compare_digest(sig, expected):
            raise ValueError("cursor does not match the query")
        raw_offset, matches, expected_offset = map(int, state.split(b":"))
        if expected_offset != offset or not 0 <= matches <= min(raw_offset, offset):
            raise ValueError("cursor does not match the result page")
        return raw_offset, matches

    async def _search_files(
        self, spec: SearchSpec, tags: list[str], rating_min: int, favorite_only: bool,
        *, resumable: bool = False, cursor: object = None, cancel: threading.Event,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        filtered = bool(tags or rating_min or favorite_only)
        bounded = filtered and resumable
        scope = self._cursor_scope(spec, tags, rating_min, favorite_only) if bounded else b""
        raw_offset = matches = 0
        if bounded and cursor is not None:
            try:
                raw_offset, matches = self._decode_cursor(scope, cursor, spec.offset)
            except (ValueError, UnicodeError):
                return _invalid_search_cursor()
        if filtered and (not bounded or cursor is None):
            can_match = await self.store.has_matching_search_metadata(tags, rating_min, favorite_only)
        else:
            can_match = True
        if not can_match:
            return {
                "items": [], "total": 0, "has_more": False, "offset": spec.offset,
                "limit": spec.limit, "elapsed_ms": round((time.perf_counter() - started) * 1000),
                "query": compile_query(spec), "source": "everything", "total_exact": True,
                "count_error": None,
            }
        # user:“那你就去完成”+(先在完整的搜索顺序上筛选资产，再按匹配结果分页)。
        source_spec = replace(spec, offset=raw_offset, limit=_SEARCH_BATCH_SIZE) if filtered else spec
        items: list[dict[str, Any]] = []
        batches = 0
        resume_cursor = None
        scan_pending = False
        while True:
            if cancel.is_set():
                raise EverythingError("cancelled", "搜索已停止")
            try:
                page = await asyncio.to_thread(self.provider.search, source_spec)
            except OSError as exc:
                # e.g. ES cannot create its transient CSV in a full temp volume.
                raise EverythingError("bad_export", "无法创建索引结果文件") from exc
            if cancel.is_set():
                raise EverythingError("cancelled", "搜索已停止")
            batches += 1
            assets = await self.store.assets_for_paths([hit.path for hit in page.items])
            next_offset = source_spec.offset + len(page.items)
            more_source = bool(page.items) and (
                next_offset < page.total if page.total is not None else len(page.items) == page.limit
            )
            for i, hit in enumerate(page.items, start=1):
                asset = assets.get(hit.path)
                if filtered and not _matches_asset_filters(asset, tags, rating_min, favorite_only):
                    continue
                if not filtered or spec.offset <= matches < spec.offset + spec.limit:
                    items.append({**hit_to_item(hit, asset), "missing": False})
                matches += 1
                if bounded and len(items) == spec.limit:
                    # Remember exactly which original row we consumed, not the end
                    # of the fetched chunk: unseen matches in its tail still belong
                    # to the next result page.
                    more_source = more_source or i < len(page.items)
                    next_offset = source_spec.offset + i
                    break
            if not filtered:
                total = page.total if page.total is not None or more_source else next_offset
                has_more = more_source
                break
            if not more_source:
                total = matches
                has_more = matches > spec.offset + spec.limit
                break
            if bounded and (len(items) == spec.limit or batches >= _SEARCH_BATCH_BUDGET):
                total = None
                has_more = True
                scan_pending = len(items) < spec.limit
                resume_cursor = self._encode_cursor(scope, next_offset, matches, spec.offset + len(items))
                break
            if matches > spec.offset + spec.limit:
                total = None
                has_more = True
                break
            source_spec = replace(source_spec, offset=next_offset)
        return {
            "items": items,
            "total": total,
            "has_more": has_more,
            "offset": spec.offset,
            "limit": spec.limit,
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
            "query": page.query,
            "source": "everything",
            "total_exact": total is not None,
            "count_error": page.count_error,
            **({"cursor": resume_cursor, "scan_pending": scan_pending} if bounded else {}),
        }

    async def _filter_assets(
        self,
        *,
        query: str,
        kinds: list[str],
        tags: list[str],
        rating_min: int,
        favorite_only: bool,
        sort: str,
        descending: bool,
        offset: int,
        limit: int,
        refresh: bool = False,
        ordered_asset_page: bool = False,
    ) -> dict[str, Any]:
        started = datetime.now()
        rows = await self.store.list_all()
        needle = query.strip().lower()
        filtered = []
        for row in rows:
            if needle and needle not in (row.path or "").lower() and needle not in (row.name or "").lower():
                continue
            if kinds and kind_of(row.path, is_dir=bool(row.is_dir)) not in kinds:
                continue
            if tags:
                owned = set(row.tags_json or [])
                if not all(tag.lower() in owned for tag in tags):
                    continue
            if rating_min and int(row.rating or 0) < rating_min:
                continue
            if favorite_only and not row.favorite:
                continue
            filtered.append(row)
        # Stable ties across pages of the full Assets view. Other callers retain their existing ordering.
        if ordered_asset_page:
            filtered.sort(key=lambda row: row.asset_id)
        if sort == "size":
            filtered.sort(key=lambda row: int(row.size or 0), reverse=descending)
        elif sort in {"date_modified", "modified"}:
            if ordered_asset_page:
                direction = -1 if descending else 1
                filtered.sort(key=lambda row: (not row.mtime_ns, direction * int(row.mtime_ns or 0)))
            else:
                filtered.sort(key=lambda row: int(row.mtime_ns or 0), reverse=not descending)
        elif sort == "rating":
            filtered.sort(key=lambda row: int(row.rating or 0), reverse=not descending)
        elif sort == "name":
            filtered.sort(key=lambda row: (row.name or "").lower(), reverse=descending)
        else:
            filtered.sort(key=lambda row: row.updated_at or datetime.min, reverse=ordered_asset_page or not descending)
        slice_ = filtered[offset:offset + limit]
        if refresh:
            await self._refresh_missing(slice_)
        elapsed = int((datetime.now() - started).total_seconds() * 1000)
        return {
            "items": [asset_to_dict(row) for row in slice_],
            "total": len(filtered),
            "elapsed_ms": elapsed,
        }

    async def _refresh_missing(self, rows: list[Any]) -> None:
        """Check that the recorded path still points to the saved file."""
        identities = await asyncio.to_thread(read_identities, [row.path for row in rows])
        for row in rows:
            identity = identities.get(row.path)
            missing = identity is None or not asset_matches_identity(row, identity)
            if missing != bool(row.missing):
                await self.store.mark_missing([row.asset_id], missing=missing)
                row.missing = missing
                row.missing_since = datetime.now() if missing else None

    # -- browse --------------------------------------------------------
    async def duplicates(self, directory: str, method: str) -> dict[str, Any]:
        groups = await asyncio.to_thread(find_duplicate_groups, normalize_path(directory), method)
        total_groups = len(groups)
        groups = groups[:100]
        rows = await asyncio.to_thread(lambda: [
            {**_fallback_hit(path), "duplicate_group": key}
            for key, paths in groups for path in paths
        ])
        assets = await self.store.assets_for_paths([item["path"] for item in rows])
        for item in rows:
            item["asset"] = _asset_summary(assets.get(item["path"]))
        return {"items": rows, "groups": len(groups), "total_groups": total_groups}

    async def roots(self) -> dict[str, Any]:
        return {"roots": await asyncio.to_thread(self._list_roots)}

    def _list_roots(self) -> list[dict[str, str]]:
        entries: list[dict[str, str]] = []
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            drive = f"{letter}:\\"
            if os.path.exists(drive):
                entries.append({"path": drive, "name": f"{letter}:", "kind": "drive"})
        home = Path.home()
        known = [
            ("桌面", home / "Desktop"),
            ("下载", home / "Downloads"),
            ("文档", home / "Documents"),
            ("图片", home / "Pictures"),
            ("视频", home / "Videos"),
            ("音乐", home / "Music"),
        ]
        for label, path in known:
            if path.is_dir():
                entries.append({"path": str(path), "name": label, "kind": "place"})
        entries.append({"path": str(home), "name": "用户目录", "kind": "place"})
        return entries

    async def browse(
        self, path: str, *, limit: int = 800, offset: int = 0, sort: str = "name", show_hidden: bool = False,
    ) -> dict[str, Any]:
        target = await asyncio.to_thread(normalize_path, path) if str(path or "").strip() else ""
        if not target:
            return {"path": "", "entries": [], "roots": await asyncio.to_thread(self._list_roots), "parent": ""}
        if not await asyncio.to_thread(os.path.isdir, target):
            return {"path": target, "entries": [], "parent": str(Path(target).parent), "error": "目录不存在"}
        # user:“吃掉……文件资源管理器它们的能力”+(大目录分页浏览，排序覆盖完整目录)。
        rows = await asyncio.to_thread(self._scan_dir, target, sort, show_hidden)
        offset = max(0, offset)
        limit = max(1, min(3000, limit))
        entries = rows[offset:offset + limit]
        assets = await self.store.assets_for_paths([item["path"] for item in entries])
        for item in entries:
            item["asset"] = _asset_summary(assets.get(item["path"]))
        parent = str(Path(target).parent)
        if parent == target:
            parent = ""
        return {
            "path": target,
            "parent": parent,
            "entries": entries,
            "total": len(rows),
            "truncated": offset + len(entries) < len(rows),
        }

    def _scan_dir(self, target: str, sort: str, show_hidden: bool) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        with os.scandir(target) as iterator:
            for entry in iterator:
                if not show_hidden and entry.name.startswith("."):
                    continue
                try:
                    stat = entry.stat(follow_symlinks=False)
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if not show_hidden:
                    attrs = getattr(stat, "st_file_attributes", 0)
                    if attrs & 0x2:  # FILE_ATTRIBUTE_HIDDEN
                        continue
                    if attrs & 0x4:  # FILE_ATTRIBUTE_SYSTEM
                        continue
                created = getattr(stat, "st_birthtime", stat.st_ctime)
                entries.append({
                    "path": str(Path(target) / entry.name),
                    "directory": target,
                    "name": entry.name,
                    "extension": "" if is_dir else Path(entry.name).suffix.lstrip(".").lower(),
                    "size": 0 if is_dir else int(stat.st_size),
                    "mtime_ns": int(stat.st_mtime_ns),
                    "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
                    "created_at": datetime.fromtimestamp(created).isoformat(timespec="seconds"),
                    "is_dir": is_dir,
                    "kind": kind_of(entry.name, is_dir=is_dir),
                })
        if sort == "size":
            entries.sort(key=lambda item: (not item["is_dir"], -int(item.get("size") or 0)))
        elif sort in {"date_modified", "modified"}:
            entries.sort(key=lambda item: (not item["is_dir"], -int(item.get("mtime_ns") or 0)))
        elif sort == "date_created":
            entries.sort(key=lambda item: item["created_at"], reverse=True)
            entries.sort(key=lambda item: not item["is_dir"])
        else:
            entries.sort(key=lambda item: (not item["is_dir"], str(item["name"]).lower()))
        return entries

    # -- preview -------------------------------------------------------
    async def stat(self, path: str) -> dict[str, Any]:
        """轻量属性：不读文件内容，给助手和结果栏用。"""
        target = await asyncio.to_thread(normalize_path, path)
        if not await asyncio.to_thread(os.path.exists, target):
            return {"path": target, "item": {}, "error": "文件不存在"}
        item = await asyncio.to_thread(_fallback_hit, target)
        record = await self.store.touch_path(target, create=False)
        item["asset"] = _asset_summary(record)
        return {"path": target, "item": item}

    async def preview(self, path: str, *, max_chars: int = 200_000, view: str = "") -> dict[str, Any]:
        target = await asyncio.to_thread(normalize_path, path)
        if not await asyncio.to_thread(os.path.exists, target):
            return {"path": target, "kind": "missing", "error": "文件不存在"}
        is_dir = await asyncio.to_thread(os.path.isdir, target)
        stat = await asyncio.to_thread(os.stat, target)
        extension = "" if is_dir else Path(target).suffix.lstrip(".").lower()
        kind = kind_of(target, is_dir=is_dir)
        mime = "inode/directory" if is_dir else (mimetypes.guess_type(target)[0] or "application/octet-stream")
        asset = await self.store.touch_path(target, create=False)
        payload: dict[str, Any] = {
            "path": target,
            "name": Path(target).name,
            "kind": kind,
            "extension": extension,
            "mime": mime,
            "size": int(stat.st_size),
            "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
            "created_at": datetime.fromtimestamp(stat.st_ctime).isoformat(timespec="seconds"),
            "is_dir": is_dir,
            "asset": asset,
            "text": "",
            "previewable": True,
            "siblings": [],
        }
        if is_dir:
            payload["previewable"] = False
            payload["entry_count"] = await asyncio.to_thread(self._count_dir, target)
            return payload
        if kind == "image":
            payload["siblings"] = await self._siblings(target, "image")
            return payload
        if kind in {"video", "audio"}:
            payload["siblings"] = await self._siblings(target, kind)
            return payload
        if extension == "pdf" or view == "metadata":
            return payload
        # user:“各类文件均能易用且美观的预览或编辑了吗”+(原文仍可读写，CSV 和压缩包分别给出结构化的快速预览)。
        if view == "archive" and extension in {"zip", "jar", "cbz", "tar"}:
            try:
                entries, truncated = await asyncio.to_thread(self._archive_preview, target)
                payload.update(entries=entries, entries_truncated=truncated)
            except (OSError, BadZipFile, tarfile.TarError) as exc:
                payload["error"] = f"无法读取压缩包目录：{exc}"
            return payload
        if extension in _TEXT_EXTENSIONS or view in {"text", "table"}:
            text, encoding = await asyncio.to_thread(self._read_text_sample, target, max_chars)
            if text is None:
                payload.update(text="", text_editable=False, previewable=False)
                return payload
            # The native editor writes UTF-8, and caps documents at 4 MiB (notes use 2 MiB).
            editor_limit = 2 if extension in {"md", "markdown"} else 4
            payload.update(text=text, text_encoding=encoding, text_editable=encoding == "UTF-8"
                           and stat.st_size <= editor_limit * 1024 * 1024)
            payload["text_truncated"] = stat.st_size > _MAX_TEXT_BYTES or len(text) >= max_chars
            if view == "table" and extension in {"csv", "tsv"}:
                try:
                    reader = csv.reader(io.StringIO(payload["text"], newline=""),
                                        delimiter="\t" if extension == "tsv" else ",", strict=True)
                    rows = list(islice(reader, 81))
                    payload["rows"] = [[cell[:1200] for cell in row[:32]] for row in rows[:80]]
                    payload["rows_truncated"] = payload["text_truncated"] or len(rows) > 80 or any(
                        len(row) > 32 or any(len(cell) > 1200 for cell in row) for row in rows
                    )
                except csv.Error:
                    pass  # Keep the original text available when the sample ends inside a cell.
            return payload
        if extension in {"docx", "xlsx", "pptx"}:
            payload["text"] = await asyncio.to_thread(self._read_office_text, target)
            return payload
        payload["previewable"] = False
        return payload

    def _count_dir(self, target: str) -> int:
        try:
            with os.scandir(target) as iterator:
                return sum(1 for _ in iterator)
        except OSError:
            return 0

    @staticmethod
    def _archive_preview(path: str) -> tuple[list[dict[str, Any]], bool]:
        if Path(path).suffix.casefold() == ".tar":
            with tarfile.open(path, "r:") as archive:
                rows = list(islice(archive, 201))
                return [{"name": row.name, "size": row.size, "is_dir": row.isdir()} for row in rows[:200]], len(rows) > 200
        with ZipFile(path) as archive:
            rows = archive.infolist()
            return [{"name": row.filename, "size": row.file_size, "is_dir": row.is_dir()} for row in rows[:200]], len(rows) > 200

    def _read_text(self, path: str, max_chars: int) -> str | None:
        return self._read_text_sample(path, max_chars)[0]

    def _read_text_sample(self, path: str, max_chars: int) -> tuple[str | None, str]:
        # user:“预览/编辑什么的你一起完善一下……保障性能”+(大日志只读预览需要的前缀)。
        with Path(path).open("rb") as handle:
            raw = handle.read(_MAX_TEXT_BYTES)
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            return raw.decode("utf-16", "replace")[:max_chars], "UTF-16"
        if b"\0" in raw:
            return None, ""
        truncated = len(raw) == _MAX_TEXT_BYTES
        for encoding in ("utf-8-sig", "gb18030", "latin-1"):
            try:
                decoded = codecs.getincrementaldecoder(encoding)().decode(raw, final=not truncated)
                label = "UTF-8" if encoding == "utf-8-sig" else encoding.upper()
                return decoded[:max_chars], label
            except (UnicodeDecodeError, LookupError):
                continue
        return None, ""

    def _read_office_text(self, path: str) -> str:
        """常用文档的纯文本预览；失败就返回空，交给系统程序打开。"""
        suffix = Path(path).suffix.lower()
        try:
            if suffix == ".docx":
                import docx

                document = docx.Document(path)
                return "\n".join(para.text for para in document.paragraphs)[:200_000]
            if suffix == ".xlsx":
                import openpyxl

                workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
                lines: list[str] = []
                for sheet in workbook.worksheets[:3]:
                    lines.append(f"# {sheet.title}")
                    for row in sheet.iter_rows(max_row=200, values_only=True):
                        values = ["" if value is None else str(value) for value in row]
                        if any(values):
                            lines.append("\t".join(values))
                workbook.close()
                return "\n".join(lines)[:200_000]
            if suffix == ".pptx":
                from pptx import Presentation

                deck = Presentation(path)
                lines = []
                for index, slide in enumerate(deck.slides, start=1):
                    lines.append(f"# 第 {index} 页")
                    for shape in slide.shapes:
                        if hasattr(shape, "text") and shape.text.strip():
                            lines.append(shape.text.strip())
                return "\n".join(lines)[:200_000]
        except Exception as exc:  # noqa: BLE001 - 预览失败不能拖垮整个文件
            return f"（无法预览这个文档：{exc}）"
        return ""

    async def _siblings(self, path: str, kind: str, limit: int = 400) -> list[dict[str, Any]]:
        directory = str(Path(path).parent)
        cache_key = f"{directory}\x00{kind}"
        cached = self._siblings_cache.get(cache_key)
        now = datetime.now().timestamp()
        if cached and now - cached[0] < 20:
            items = cached[1]
        else:
            items = await asyncio.to_thread(self._scan_siblings, directory, kind, limit)
            self._siblings_cache[cache_key] = (now, items)
            if len(self._siblings_cache) > 40:
                self._siblings_cache.clear()
        # 当前文件排在第一，预览器左右键从它开始。
        current = os.path.normcase(path)
        items = sorted(items, key=lambda item: 0 if os.path.normcase(item["path"]) == current else 1)
        return items

    def _scan_siblings(self, directory: str, kind: str, limit: int) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        try:
            with os.scandir(directory) as iterator:
                for entry in iterator:
                    try:
                        if not entry.is_file(follow_symlinks=False):
                            continue
                    except OSError:
                        continue
                    if kind_of(entry.name) != kind:
                        continue
                    items.append({"path": str(Path(directory) / entry.name), "name": entry.name})
                    if len(items) >= limit:
                        break
        except OSError:
            return []
        return items

    async def thumbs(self, paths: Iterable[str], *, size: int = 320) -> dict[str, Any]:
        size = max(64, min(512, int(size)))
        wanted = [normalize_path(path) for path in list(paths)[:_MAX_THUMBS] if str(path).strip()]
        return await asyncio.to_thread(self._build_thumbs, wanted, size)

    def _build_thumbs(self, paths: list[str], size: int) -> dict[str, Any]:
        from PIL import Image, ImageOps

        results: list[dict[str, Any]] = []
        for path in paths:
            try:
                stamp = os.stat(path).st_mtime_ns
            except OSError:
                stamp = 0
            cache_key = f"{path_key(path)}\x00{size}\x00{stamp}"
            with self._thumb_lock:
                cached = self._thumb_cache.get(cache_key)
                if cached is not None:
                    self._thumb_cache.move_to_end(cache_key)
                    results.append({"path": path, "mime": cached[1], "data": base64.b64encode(cached[2]).decode("ascii")})
                    continue
            native_icon = os.name == "nt" and Path(path).suffix.lower() in ICON_EXTENSIONS
            if (not native_icon and kind_of(path) != "image") or not os.path.isfile(path):
                results.append({"path": path, "mime": "", "data": ""})
                continue
            try:
                # user:“如果那个文件有自己的图标，就直接用它自己的图标”+(同一批缩略图请求可读取 Windows 文件的专属图标)。
                if native_icon:
                    payload = read_native_icon(path)
                    mime = "image/png"
                else:
                    mime = "image/jpeg"
                    with Image.open(path) as image:
                        image = ImageOps.exif_transpose(image)
                        if image.mode not in ("RGB", "RGBA"):
                            image = image.convert("RGBA")
                        image.thumbnail((size, size))
                        buffer = io.BytesIO()
                        if image.mode == "RGBA":
                            canvas = Image.new("RGB", image.size, (255, 255, 255))
                            canvas.paste(image, mask=image.split()[-1])
                            canvas.save(buffer, format="JPEG", quality=82)
                        else:
                            image.save(buffer, format="JPEG", quality=82)
                        payload = buffer.getvalue()
            except Exception:  # noqa: BLE001 - 个别图片解不开不影响整批
                payload = b""
            if not payload:
                results.append({"path": path, "mime": "", "data": ""})
                continue
            with self._thumb_lock:
                previous = self._thumb_cache.get(cache_key)
                self._thumb_cache[cache_key] = (datetime.now().timestamp(), mime, payload)
                self._thumb_bytes += len(payload) - (len(previous[2]) if previous else 0)
                while self._thumb_bytes > _THUMB_CACHE_BYTES and len(self._thumb_cache) > 1:
                    _, (_, _, dropped) = self._thumb_cache.popitem(last=False)
                    self._thumb_bytes -= len(dropped)
            results.append({"path": path, "mime": mime, "data": base64.b64encode(payload).decode("ascii")})
        return {"items": results}

    # -- assets --------------------------------------------------------
    async def asset_get(self, path: str) -> dict[str, Any]:
        target = normalize_path(path)
        record = await self.store.touch_path(target, create=False)
        return {"path": target, "asset": record}

    async def asset_update(self, payload: dict[str, Any]) -> dict[str, Any]:
        path = str(payload.get("path") or "").strip()
        if not path:
            raise ValueError("缺少文件路径")
        record = await self.store.update_path(
            path,
            favorite=payload.get("favorite") if "favorite" in payload else None,
            rating=payload.get("rating") if "rating" in payload else None,
            tags=payload.get("tags") if "tags" in payload else None,
            add_tags=payload.get("add_tags"),
            remove_tags=payload.get("remove_tags"),
            display_name=payload.get("display_name") if "display_name" in payload else None,
            note=payload.get("note") if "note" in payload else None,
        )
        return {"asset": record}

    async def asset_list(self, payload: dict[str, Any]) -> dict[str, Any]:
        ordered_page = payload.get("ordered_asset_page") is True
        sort = str(payload.get("sort") or "recent")
        if ordered_page and sort == "date_created":
            return {"assets": [], "has_more": False, "error": {
                "code": "unsupported_asset_sort", "message": "资产没有记录文件创建时间。",
            }}
        offset = int(payload.get("offset") or 0)
        limit = min(500, int(payload.get("limit") or 100))
        if ordered_page:
            offset, limit = max(0, offset), max(1, limit)
        result = await self._filter_assets(
            query=str(payload.get("query") or ""),
            kinds=[str(item) for item in (payload.get("kinds") or []) if str(item).strip()],
            tags=[str(item) for item in (payload.get("tags") or []) if str(item).strip()],
            rating_min=int(payload.get("rating_min") or 0),
            favorite_only=bool(payload.get("favorite_only")),
            sort=sort,
            descending=bool(payload.get("descending")),
            offset=offset,
            limit=limit,
            refresh=bool(payload.get("refresh")),
            ordered_asset_page=ordered_page,
        )
        return {
            "assets": result["items"],
            "total": result["total"],
            "elapsed_ms": result["elapsed_ms"],
            **({"has_more": offset + len(result["items"]) < result["total"]} if ordered_page else {}),
        }

    async def asset_forget(self, asset_ids: list[str]) -> dict[str, Any]:
        """只移除管理记录，磁盘文件原样保留。"""
        deleted = await self.store.forget(asset_ids)
        return {"deleted": deleted}

    async def asset_relink(self, asset_id: str, path: str) -> dict[str, Any]:
        target = normalize_path(path)
        try:
            identity = await asyncio.to_thread(identity_for, target)
        except OSError as exc:
            raise ValueError(f"无法确认这个文件: {exc}") from exc
        existing = await self.store.get(asset_id)
        if existing is None:
            raise ValueError("资产记录不存在")
        if existing.identity_kind == "fileid" and identity.identity_key != existing.identity_key:
            raise ValueError("这个文件与原来的资产不是同一份文件，不能直接关联")
        record = await self.store.relink(asset_id, target)
        if record is None:
            raise ValueError("重新关联失败")
        return {"asset": record}

    # -- collections ---------------------------------------------------
    async def collections(self) -> dict[str, Any]:
        return {"collections": await self.store.list_collections()}

    async def collection_create(self, payload: dict[str, Any]) -> dict[str, Any]:
        record = await self.store.create_collection(
            str(payload.get("name") or ""),
            kind=str(payload.get("kind") or "manual"),
            query=payload.get("query") if isinstance(payload.get("query"), dict) else {},
        )
        return {"collection": record}

    async def collection_update(self, payload: dict[str, Any]) -> dict[str, Any]:
        record = await self.store.update_collection(
            str(payload.get("collection_id") or ""),
            name=payload.get("name"),
            query=payload.get("query") if isinstance(payload.get("query"), dict) else None,
        )
        if record is None:
            raise ValueError("集合不存在")
        return {"collection": record}

    async def collection_delete(self, collection_id: str) -> dict[str, Any]:
        return {"deleted": await self.store.delete_collection(collection_id)}

    async def collection_items(
        self, collection_id: str, *, limit: int = 300, offset: int = 0,
        resumable: bool = False, cursor: object = None, search_id: object = None,
    ) -> dict[str, Any]:
        async with self.store.session_factory() as db:
            from lamtools_core.app.core_db import CoreFileCollection

            collection = await db.get(CoreFileCollection, collection_id)
            if collection is None:
                raise ValueError("集合不存在")
            kind = collection.kind
            query = dict(collection.query_json or {})
            name = collection.name
        if kind != "smart":
            if resumable and cursor is not None:
                return _invalid_search_cursor()
            rows = await self.store.collection_assets(collection_id)
            visible = rows[offset:offset + limit]
            await self._refresh_missing(visible)
            items = [_asset_as_item(asset_to_dict(row)) for row in visible]
            return {"collection_id": collection_id, "name": name, "kind": kind, "query": query, "items": items, "total": len(rows)}
        items = await self._evaluate_smart({**query, "search_id": search_id}, limit=limit, offset=offset, resumable=resumable, cursor=cursor)
        return {
            "collection_id": collection_id,
            "name": name,
            "kind": kind,
            "query": query,
            **items,
        }

    async def _evaluate_smart(
        self, query: dict[str, Any], *, limit: int, offset: int,
        resumable: bool = False, cursor: object = None,
    ) -> dict[str, Any]:
        spec = _parse_spec(query)
        return await self.search({
            **query, "offset": offset, "limit": limit, "refresh": True,
            "resumable": resumable, "cursor": cursor,
            "only_assets": not _has_file_conditions(spec) or bool(query.get("only_assets")),
        })

    async def collection_add(self, collection_id: str, paths: list[str]) -> dict[str, Any]:
        asset_ids: list[str] = []
        for path in paths[:500]:
            try:
                asset_ids.append(await self.store.asset_id_for_path(str(path)))
            except (OSError, ValueError):
                continue
        added = await self.store.add_to_collection(collection_id, asset_ids)
        return {"added": added, "assets": len(asset_ids)}

    async def collection_remove(self, collection_id: str, asset_ids: list[str]) -> dict[str, Any]:
        return {"removed": await self.store.remove_from_collection(collection_id, asset_ids)}

    # -- file actions --------------------------------------------------
    async def create_file_link(self, path: str) -> str:
        return await self.store.asset_id_for_path(path)

    async def read_note(self, directory: str, path: str) -> dict[str, Any]:
        # user:“吃掉Obsidian 和 everything 以及文件资源管理器它们的能力”+(笔记里的本机资产链接随 Library 中的移动和改名走)。
        note = await asyncio.to_thread(self.notes.read, directory, path)
        links = [
            (link, link["target"].removeprefix("asset:"))
            for link in note["links"] if link["target"].startswith("asset:")
        ]
        if links:
            records = await self.store.assets_by_ids(list({asset_id for _, asset_id in links}))
            identities = await asyncio.to_thread(read_identities, [record.path for record in records])
            current = {
                record.asset_id: record.path for record in records
                if (identity := identities.get(record.path)) is not None and asset_matches_identity(record, identity)
            }
            for link, asset_id in links:
                if asset_id in current:
                    link.update(kind="file", path=current[asset_id])
        return note

    async def save_note(self, directory: str, path: str, content: str, revision: str) -> dict[str, Any]:
        # user:“文件预览/编辑什么的你一起完善一下”+(编辑原件后保留它已有的资产信息)。
        async with self._note_write_lock:
            target = str(await asyncio.to_thread(self.notes.absolute_note, directory, path))
            asset = await self.store.touch_path(target, create=False) if revision else None
            saved = await asyncio.to_thread(self.notes.save, directory, path, content, revision)
            if asset is not None:
                await self.store.relink(asset["asset_id"], target)
            return saved

    async def operate(self, payload: dict[str, Any]) -> dict[str, Any]:
        action = str(payload.get("op") or "").strip().lower()
        paths = [normalize_path(str(item)) for item in (payload.get("paths") or []) if str(item).strip()]
        assets = {}
        if action in {"move", "rename", "trash", "delete"}:
            # user:“检查一遍是否均实现到位，并找出最大的问题修复”+(操作前核对源文件，避免把旧路径上的资产转给无关文件)。
            assets = await self.store.assets_for_paths(paths)
        result = await asyncio.to_thread(
            operate_files,
            action,
            paths=paths,
            target_dir=str(payload.get("target_dir") or ""),
            new_name=str(payload.get("new_name") or ""),
            conflict=str(payload.get("conflict") or "rename"),
            confirm=bool(payload.get("confirm")),
            expected_source_version=payload.get("expected_source_version"),
        )
        await self._sync_assets_after_ops(action, result, assets)
        return result

    async def _sync_assets_after_ops(
        self, action: str, result: dict[str, Any], assets: dict[str, dict[str, Any]],
    ) -> None:
        """Library 自己移动/改名后，资产记录立刻跟过去，不等下一次搜索。"""
        for item in result.get("items", []):
            if item.get("status") != "ok":
                continue
            source = str(item.get("path") or "")
            target = str(item.get("target") or "")
            record = assets.get(source)
            if record is None:
                continue
            if action in {"move", "rename"} and target:
                await self.store.relink(record["asset_id"], target)
            elif action in {"trash", "delete"} and path_key(record["path"]) == path_key(source):
                await self.store.mark_missing([record["asset_id"]], missing=True)

    async def open_path(self, path: str, *, editor: str = "") -> dict[str, Any]:
        if editor == "office":
            original = await self.raw_path(path)
            if await asyncio.to_thread(open_office_editor, original):
                return {"opened": str(original)}
        await asyncio.to_thread(open_with_system, path)
        return {"opened": normalize_path(path)}

    async def reveal_path(self, path: str) -> dict[str, Any]:
        await asyncio.to_thread(reveal_in_explorer, path)
        return {"revealed": normalize_path(path)}

    async def raw_path(self, path: str) -> Path:
        target = Path(await asyncio.to_thread(normalize_path, path))
        if not await asyncio.to_thread(target.is_file):
            raise FileNotFoundError(str(target))
        return target


def _has_file_conditions(spec: SearchSpec) -> bool:
    return bool(
        spec.query.strip() or spec.kinds or spec.scope or spec.extensions
        or spec.size_min is not None or spec.size_max is not None
        or spec.modified_within_days or spec.created_within_days
    )


def _matches_asset_filters(asset: dict[str, Any] | None, tags: list[str], rating_min: int, favorite_only: bool) -> bool:
    if asset is None:
        return not (tags or rating_min or favorite_only)
    owned = set(asset["tags"])
    if tags and not all(tag.lower() in owned for tag in tags):
        return False
    if rating_min and asset["rating"] < rating_min:
        return False
    if favorite_only and not asset["favorite"]:
        return False
    return True


def _asset_as_item(record: dict[str, Any]) -> dict[str, Any]:
    path = str(record.get("path") or "")
    return {
        "path": path,
        "name": record.get("name") or Path(path).name,
        "directory": str(Path(path).parent),
        "extension": record.get("extension") or Path(path).suffix.lstrip(".").lower(),
        "size": int(record.get("size") or 0),
        "modified_at": datetime.fromtimestamp(int(record.get("mtime_ns") or 0) / 1e9).isoformat(timespec="seconds")
        if record.get("mtime_ns") else "",
        "created_at": "",
        "is_dir": bool(record.get("is_dir")),
        "missing": bool(record.get("missing")),
        "kind": kind_of(path, is_dir=bool(record.get("is_dir"))),
        "asset": {
            "asset_id": record.get("asset_id", ""),
            "display_name": record.get("display_name", ""),
            "favorite": bool(record.get("favorite")),
            "rating": int(record.get("rating") or 0),
            "tags": list(record.get("tags") or []),
            "note": record.get("note", ""),
            "missing": bool(record.get("missing")),
        },
    }


def hit_to_item(hit: FileHit, asset: Any = None) -> dict[str, Any]:
    item = hit.to_dict()
    item["kind"] = kind_of(hit.path, is_dir=hit.is_dir)
    item["asset"] = _asset_summary(asset)
    return item
