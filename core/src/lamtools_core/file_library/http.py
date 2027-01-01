"""A received file is not a project artifact until its owner requests import.

No network transport lives here. The host resolves the source on its own disk.
A published copy and a SQLite artifact are separate durable facts; retry can
finish registration after an interruption without copying again.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import mimetypes
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..artifact.store import ArtifactStore, _normalize_path
from ..app.core_db import CoreArtifact, CoreProject
from ..app.plan_library import PLAN_LIBRARY_DIRNAME
from ..artifact.registry import kind_from_mime
from ..plugin_system.file_lock import FileLockBusy, locked_file
from ..library.file_ops import file_version_token

_BLOCK = 1024 * 1024
_MAX_BYTES = 8 * 1024**3
_TOKEN = re.compile(r"[A-Za-z0-9_-]{1,128}")
_STAGE_KEY = re.compile(r"[0-9a-f]{64}")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_BAD_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *("COM" + str(n) for n in range(10)), *("LPT" + str(n) for n in range(10))}


class ReceiveImport(BaseModel):
    # A desktop receipt has a dated in-box location. Android passes a native
    # staging key, never the phone's cache path and never a Windows path.
    receipt_id: str = Field(min_length=1, max_length=128)
    from_peer: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=300)
    size: int = Field(ge=0, le=_MAX_BYTES)
    relative: str | None = Field(default=None, max_length=380)
    staging_key: str | None = Field(default=None, min_length=64, max_length=64)


class ImportConflict(ValueError):
    pass


def _is_link(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def _within(root: Path, *parts: str, make_dirs: bool = False) -> Path:
    root = root.resolve(strict=True)
    target = root
    for index, name in enumerate(parts):
        if not name or name in {".", ".."} or _BAD_NAME.search(name):
            raise ValueError("文件引用格式无效")
        target = target / name
        if make_dirs:
            target.mkdir(exist_ok=True)
        try:
            info = target.lstat()
        except FileNotFoundError:
            if index != len(parts) - 1:
                raise
            break
        if _is_link(info):
            raise ValueError("文件引用不能经过链接或重定向目录")
    return target


def _receipt_identity(item: ReceiveImport) -> dict[str, Any]:
    if not _TOKEN.fullmatch(item.receipt_id) or not _TOKEN.fullmatch(item.from_peer):
        raise ValueError("传输回执无效")
    if bool(item.relative) == bool(item.staging_key):
        raise ValueError("回执必须来自一个明确的本机接收目录")
    if item.staging_key and (
        not _STAGE_KEY.fullmatch(item.staging_key)
        or item.staging_key != hashlib.sha256(f"{item.from_peer}:{item.receipt_id}".encode()).hexdigest()
    ):
        raise ValueError("手机暂存回执与传输不符")
    if item.relative:
        parts = item.relative.split("/")
        if len(parts) != 2 or not _DAY.fullmatch(parts[0]) or _BAD_NAME.search(parts[1]) or parts[1] in {"", ".", ".."}:
            raise ValueError("接收目录回执无效")
    name = _BAD_NAME.sub("_", item.name).strip(" .")[:180].rstrip(" .")
    if not name:
        name = "file"
    if name.split(".", 1)[0].upper() in _RESERVED:
        name = "_" + name
    return {
        "peer": item.from_peer, "id": item.receipt_id, "original_name": item.name,
        "name": name, "size": item.size, "source_ref": item.relative or item.staging_key,
    }


def _source(data_dir: Path, item: ReceiveImport) -> Path:
    if item.relative:
        # Desktop starts the receiver outside the Core instance's data root.
        # The host passes its exact receive directory; never fall back to an
        # unrelated same-named file when that directory is unavailable.
        configured = os.environ.get("SUNDAY_RECEIVED_ROOT")
        if configured:
            root = Path(configured)
            if not root.is_absolute() or not root.name:
                raise ValueError("本机收件目录无效")
            received_root = _within(root.parent, root.name)
        else:
            home = os.environ.get("LAMTOOLS_HOME")
            received_root = _within(Path(home) if home else data_dir, "received")
        if not received_root.is_dir():
            raise FileNotFoundError("当前设备没有这个收件目录")
        return _within(received_root, *item.relative.split("/"))
    # The Android Rust host publishes only this digest-keyed staging file, not
    # a user path. The existing guest bind mounts ../ as /root/.sunday.
    return _within(data_dir.parent, "file-library-stage", str(item.staging_key))


def _fingerprint(info: os.stat_result) -> tuple[int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _rename_version(info: os.stat_result) -> str:
    return file_version_token(_fingerprint(info))


def _rename_name(value: Any) -> str:
    if (type(value) is not str or not value or len(value.encode("utf-8")) > 255
            or value != value.strip() or value.endswith(".") or value in {".", ".."}
            or _BAD_NAME.search(value) or value.split(".", 1)[0].upper() in _RESERVED):
        raise ValueError("名称必须是一个有效文件名，不能含分隔符、保留名或首尾空格")
    return value


async def _project_rename_source(core: Any, project: Any, relative: str) -> tuple[Path, str]:
    parts = relative.split("/")
    if (parts[0].casefold() == PLAN_LIBRARY_DIRNAME.casefold()
            or any(part.casefold() in {".lam", ".git", ".sunday"} for part in parts)):
        raise ValueError("此文件由方案库或项目元数据管理，请使用对应页面")
    root = await asyncio.to_thread(Path(project.work_root).resolve, strict=True)
    source = await asyncio.to_thread(_within, root, *parts)
    info = await asyncio.to_thread(source.lstat)
    if _is_link(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError("此处只支持普通项目文件，不支持目录或链接")
    normalized, _, _ = await asyncio.to_thread(
        _normalize_path, root, "workspace://" + source.relative_to(root).as_posix(),
    )
    async with core.artifact_store.session_factory() as db:
        registered = await db.scalar(select(CoreArtifact.id).where(
            CoreArtifact.project_id == project.id,
            CoreArtifact.normalized_path == normalized,
        ))
    if registered is not None:
        raise ValueError("此文件已登记为项目资料，不能在这里改动它的原路径")
    return source, _rename_version(info)


def _copy_verified(source: Path, target: Path, size: int) -> str:
    info = source.lstat()
    if _is_link(info) or not stat.S_ISREG(info.st_mode) or info.st_size != size:
        raise ImportConflict("收件内容已变更；请让对方重新发送")
    stamp = _fingerprint(info)
    digest = hashlib.sha256()
    with source.open("rb") as read, target.open("xb") as output:
        if _fingerprint(os.fstat(read.fileno())) != stamp:
            raise ImportConflict("收件内容已变更；请重新发送")
        total = 0
        while chunk := read.read(_BLOCK):
            total += len(chunk)
            if total > size:
                raise ImportConflict("收件内容已变更；请重新发送")
            output.write(chunk)
            digest.update(chunk)
        if total != size or _fingerprint(os.fstat(read.fileno())) != stamp or _fingerprint(source.stat()) != stamp:
            raise ImportConflict("复制期间收件内容已变更；未登记到项目")
        output.flush()
        os.fsync(output.fileno())
    return "sha256:" + digest.hexdigest()


def _existing(final: Path, identity: dict[str, Any]) -> tuple[Path, str]:
    manifest = _within(final, "receipt.json")
    with manifest.open("rb") as stream:
        raw = stream.read(4097)
    if len(raw) > 4096:
        raise ImportConflict("项目已有不同的收件回执")
    saved = json.loads(raw)
    if not isinstance(saved, dict) or any(saved.get(key) != value for key, value in identity.items()):
        raise ImportConflict("这个传输编号已用于另一份收件")
    digest = saved.get("revision")
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ImportConflict("项目收件回执损坏")
    target = _within(final, "original", identity["name"])
    info = target.lstat()
    if _is_link(info) or not stat.S_ISREG(info.st_mode) or info.st_size != identity["size"]:
        raise ImportConflict("已入库原件不再可用；没有复制第二份或改写现有登记")
    # A same-length change must not turn a retry into a new artifact.
    with target.open("rb") as stream:
        hash_now = "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()
        if hash_now != digest or _fingerprint(os.fstat(stream.fileno())) != _fingerprint(info):
            raise ImportConflict("已入库原件已变更；没有重新登记")
    return target, digest


def _publish(root: Path, data_dir: Path, item: ReceiveImport, key: str, identity: dict[str, Any]) -> tuple[str, str]:
    # app data + project + receipt are host-local; no network bytes are parsed
    # here. The original in the receive directory is never deleted here.
    lock = _within(data_dir, "file-library-locks", make_dirs=True) / (key + ".lock")
    with locked_file(lock):
        dest = _within(root, ".lam", "artifacts", "received-files", make_dirs=True)
        final = _within(dest, key)
        if final.exists():
            target, revision = _existing(final, identity)
            return target.relative_to(root).as_posix(), revision
        source = _source(data_dir, item)
        stage = Path(tempfile.mkdtemp(prefix=".incoming-", dir=dest))
        try:
            original = stage / "original"
            original.mkdir()
            revision = _copy_verified(source, original / identity["name"], identity["size"])
            with (stage / "receipt.json").open("x", encoding="utf-8") as receipt:
                json.dump({**identity, "revision": revision}, receipt, ensure_ascii=False)
                receipt.flush()
                os.fsync(receipt.fileno())
            stage.rename(final)  # Same directory; published bytes and receipt appear together.
            return (final / "original" / identity["name"]).relative_to(root).as_posix(), revision
        finally:
            if stage.exists():
                shutil.rmtree(stage)


def _local_only(request: Request) -> None:
    # The authenticated P2P broker labels proxied calls itself. A paired
    # peer may edit its authorised project, but cannot claim a local receipt
    # or use this device’s private file-picker staging.
    if request.headers.get("x-sunday-file-caller") == "paired":
        raise HTTPException(403, "此操作需在持有原件的设备上进行")


def create_file_library_router(core_handle: Callable[[], Any], data_dir: Path, library_handle: Callable[[], Any]) -> APIRouter:
    router = APIRouter()

    @router.post("/file-library/projects/{project_id}/received")
    async def import_received(project_id: str, item: ReceiveImport, request: Request) -> dict[str, Any]:
        _local_only(request)
        core = core_handle()
        if core is None:
            raise HTTPException(503, "资料库尚未准备好")
        project = await core.project_store.get(project_id)
        if project is None:
            raise HTTPException(404, "目标项目不存在")
        try:
            identity = _receipt_identity(item)
            key = hashlib.sha256(f"{project.id}\0{item.from_peer}\0{item.receipt_id}".encode()).hexdigest()
            intent = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            path = f".lam/artifacts/received-files/{key}/original/{identity['name']}"
            store: ArtifactStore = core.artifact_store
            # A durable receipt is historical. A later edit or removal does
            # not trigger another copy or make the old ingest unacknowledged.
            record = await store.get(key, check_availability=False)
            if record is None:
                root = await asyncio.to_thread(Path(project.work_root).resolve, strict=True)
                published, revision = await asyncio.to_thread(_publish, root, data_dir, item, key, identity)
                if published != path:
                    raise ImportConflict("收件落点与所选项目不一致")
                mime = mimetypes.guess_type(identity["name"])[0] or "application/octet-stream"

                async def register(db: Any):
                    current = await db.get(CoreProject, project.id)
                    if current is None or await asyncio.to_thread(Path(current.work_root).resolve) != root:
                        raise ImportConflict("项目在导入期间换了位置；原件仍在，不会登记到别处")
                    if await db.get(CoreArtifact, key) is not None:
                        return None
                    normalized, _, _ = await asyncio.to_thread(_normalize_path, root, "workspace://" + path)
                    present = await db.scalar(select(CoreArtifact.id).where(
                        CoreArtifact.project_id == project.id, CoreArtifact.normalized_path == normalized,
                    ))
                    if present is not None:
                        raise ImportConflict("这个落点已被另一条资料占用；没有覆盖登记")
                    return await store.register(
                        project_id=project.id, work_root=root, path="workspace://" + path,
                        kind=kind_from_mime(mime), mime_type=mime, name=identity["original_name"],
                        source="user_upload", role="input", preferred_id=key, reactivate=False,
                        provenance={"origin": "device_transfer", "receive_receipt": key,
                                    "receive_identity": intent, "revision": revision},
                        transaction=db, check_availability=False,
                    )

                record = await store.write_coordinator.run(register) or await store.get(key, check_availability=False)
            if record is None:
                raise ImportConflict("尚未确认入库，可重试同一条收件")
            if record.project_id != project.id or record.path != "workspace://" + path or record.provenance.get("receive_identity") != intent:
                raise ImportConflict("目标资料登记已有不同的原件")
            revision = record.provenance.get("revision")
        except FileNotFoundError as error:
            raise HTTPException(404, "收件原件或项目目录已不存在；没有登记") from error
        except (ImportConflict, FileLockBusy) as error:
            raise HTTPException(409, str(error)) from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except OSError as error:
            raise HTTPException(503, "未能确认入库；保留原件，可重试同一条收件") from error
        return {
            "artifact_id": record.artifact_id, "project_id": project.id,
            "state": "removed" if record.deleted else "imported",
            "received_revision": revision,
            "file": {"owner": "local", "project_id": project.id, "path": path},
        }

    @router.post("/file-library/native/transfer-source")
    async def native_transfer_source(request: Request, body: dict[str, Any]) -> dict[str, Any]:
        # Called by the local broker only. Generic paired core_http strips
        # this capability header; it never gets a host path from this route.
        token = os.environ.get("SUNDAY_REMOTE_DESKTOP_LOCAL_TOKEN", "")
        provided = request.headers.get("x-sunday-local-host", "")
        if not token or not provided.isascii() or not hmac.compare_digest(token, provided):
            raise HTTPException(403, "只能由本机传输宿主解析原件")
        if body.get("scope") == "host":
            raw = body.get("path")
            if type(raw) is not str or not raw or len(raw) > 4096:
                raise HTTPException(422, "请给出主机文件路径")
            path = Path(raw)
            # A local volume only: do not turn a paired user's request into
            # a connection to an arbitrary network share or a device namespace.
            if not path.is_absolute() or (os.name == "nt" and not re.fullmatch(r"[A-Za-z]:", path.drive)):
                raise HTTPException(422, "请选择电脑上的本地盘符和文件")
            try:
                target = await asyncio.to_thread(_within, Path(path.anchor), *path.parts[1:])
                info = await asyncio.to_thread(target.lstat)
                if _is_link(info) or not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_BYTES:
                    raise ValueError("只支持不超过 8 GiB 的普通文件")
            except (OSError, ValueError) as error:
                raise HTTPException(404, "文件不存在、不可读取或超过 8 GiB") from error
            return {"source": str(target), "name": target.name, "size": info.st_size}
        core = core_handle()
        project_id, relative = body.get("project_id"), body.get("path")
        if type(project_id) is not str or type(relative) is not str or not relative or len(relative) > 4096:
            raise HTTPException(422, "请给出项目文件引用")
        project = await core.project_store.get(project_id) if core is not None else None
        if project is None:
            raise HTTPException(404, "原件项目不存在")
        root = Path(project.work_root)
        try:
            target = await asyncio.to_thread(_within, root, *relative.split("/"))
            info = await asyncio.to_thread(target.lstat)
            if _is_link(info) or not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_BYTES:
                raise ValueError("只支持不超过 8 GiB 的项目文件")
        except (OSError, ValueError) as error:
            raise HTTPException(404, "没有可发送的项目原件") from error
        return {"source": str(target), "name": target.name, "size": info.st_size}

    @router.get("/file-library/projects/{project_id}/rename-capability")
    async def rename_capability(project_id: str, path: str) -> dict[str, Any]:
        core = core_handle()
        if core is None or library_handle() is None:
            raise HTTPException(503, "文件能力尚未准备好")
        if not path or len(path) > 4096:
            raise HTTPException(422, "项目文件引用无效")
        project = await core.project_store.get(project_id)
        if project is None:
            raise HTTPException(404, "项目不存在")
        try:
            _source, version = await _project_rename_source(core, project, path)
            return {"supported": True, "path": path, "version": version}
        except (ValueError, OSError):
            return {"supported": False, "path": path}

    @router.post("/file-library/projects/{project_id}/action")
    async def project_file_action(project_id: str, body: dict[str, Any]) -> dict[str, Any]:
        core = core_handle()
        service = library_handle()
        if core is None or service is None:
            raise HTTPException(503, "文件能力尚未准备好")
        project = await core.project_store.get(project_id)
        if project is None:
            raise HTTPException(404, "项目不存在")
        action = body.get("action")
        paths = body.get("paths")
        if type(action) is not str or action not in {"favorite", "tag", "delete", "copy", "rename"} or not isinstance(paths, list) or not 1 <= len(paths) <= 100:
            raise HTTPException(422, "请选择不多于 100 个文件")
        if any(type(path) is not str or not path or len(path) > 4096 for path in paths):
            raise HTTPException(422, "项目文件引用无效")
        if action == "delete" and body.get("confirm") is not True:
            raise HTTPException(409, "删除需要明确确认")
        root = Path(project.work_root)
        try:
            if action == "rename":
                if len(paths) != 1:
                    raise HTTPException(422, "一次只能重命名一个文件")
                name = _rename_name(body.get("new_name"))
                source, version = await _project_rename_source(core, project, paths[0])
                if version != body.get("expected_version"):
                    raise HTTPException(409, "原件已发生变化，请刷新后重新选择")
                target = source.with_name(name)
                if target == source:
                    raise HTTPException(422, "请选择不同的名称；此设备不支持仅改大小写")
                resolved_root = await asyncio.to_thread(root.resolve, strict=True)
                relative = target.relative_to(resolved_root).as_posix()
                warning = ""
                try:
                    result = await service.operate({
                        "op": "rename", "paths": [str(source)], "new_name": name, "conflict": "skip",
                        "expected_source_version": version,
                    })
                except Exception:
                    # The rename is already committed if only the existing
                    # asset index update failed; do not tell UI to rename it again.
                    try:
                        installed = await asyncio.to_thread(target.lstat)
                        old_remains = await asyncio.to_thread(source.exists)
                        if old_remains or _rename_version(installed) != version:
                            raise
                    except OSError:
                        raise HTTPException(503, "无法确认重命名结果，请刷新文件列表") from None
                    warning = "文件已重命名，收藏索引暂未同步"
                else:
                    if result.get("skipped"):
                        raise HTTPException(409, "同名文件已存在，未覆盖")
                    row = next(iter(result.get("items") or []), {})
                    if row.get("code") == "source_changed":
                        raise HTTPException(409, "文件已发生变化，请刷新后重新选择")
                    if row.get("status") != "ok" or row.get("target") != str(target):
                        raise HTTPException(422, row.get("message") or "无法重命名此文件")
                return {"from": paths[0], "path": relative, "name": name, "warning": warning}
            sources = [await asyncio.to_thread(_within, root, *value.split("/")) for value in dict.fromkeys(paths)]
            # This surface is file selection only; a folder cannot become an
            # unreviewed recursive delete or copy.
            if await asyncio.to_thread(lambda: any(not source.is_file() for source in sources)):
                raise ValueError("只能处理仍在项目里的文件")
            if action == "copy":
                folder = body.get("directory", "")
                if type(folder) is not str or len(folder) > 4096:
                    raise ValueError("请选择复制目标")
                dest = (await asyncio.to_thread(_within, root, *folder.split("/"))
                        if folder else await asyncio.to_thread(root.resolve, strict=True))
                if not await asyncio.to_thread(dest.is_dir):
                    raise ValueError("复制目标不是文件夹")
                # Copy into a chosen folder; avoid accidental mutation of the
                # original or treating a self-copy as successful.
                if any(source.parent == dest for source in sources):
                    raise ValueError("请选择另一个文件夹粘贴，原文件没有变更")
                return await service.operate({
                    "op": "copy", "paths": [str(source) for source in sources],
                    "target_dir": str(dest), "conflict": "rename",
                })
            if action == "delete":
                return await service.operate({"op": "delete", "paths": [str(source) for source in sources], "confirm": True})
            tag = body.get("tag")
            if action == "tag" and (type(tag) is not str or not tag.strip() or len(tag) > 64):
                raise ValueError("请输入 1–64 字的标签")
            patch = {"favorite": True} if action == "favorite" else {"add_tags": [tag.strip()]}
            changes = 0
            for source in sources:
                if (await service.asset_update({"path": str(source), **patch})).get("asset"):
                    changes += 1
            return {"ok": changes, "failed": len(sources) - changes, "skipped": 0}
        except (OSError, ValueError) as error:
            raise HTTPException(422, str(error)) from error

    @router.post("/file-library/projects/{project_id}/phone-source")
    async def phone_source(project_id: str, body: dict[str, Any], request: Request) -> dict[str, Any]:
        _local_only(request)
        # Only the installed guest shares this path with its native host.
        mount = Path("/root/.sunday")
        if data_dir.parent != mount:
            raise HTTPException(404, "此设备不是 SundayM 本机环境")
        relative = body.get("path")
        if type(relative) is not str or not relative or len(relative) > 4096:
            raise HTTPException(422, "请给出手机项目文件引用")
        core = core_handle()
        project = await core.project_store.get(project_id) if core is not None else None
        if project is None:
            raise HTTPException(404, "手机上的原件项目不存在")
        try:
            root = Path(project.work_root).resolve(strict=True)
            root.relative_to(mount)
            target = await asyncio.to_thread(_within, root, *relative.split("/"))
            info = await asyncio.to_thread(target.lstat)
            if _is_link(info) or not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_BYTES:
                raise ValueError("这个文件不能发送")
        except (OSError, ValueError) as error:
            raise HTTPException(404, "没有可发送的手机项目原件") from error
        return {"source": str(target), "name": target.name, "size": info.st_size}

    @router.get("/file-library/picked-file")
    async def picked_file(request: Request, path: str, limit: int = 50 * 1024**2) -> FileResponse:
        _local_only(request)
        # A path from the chat/plan picker is a private phone inbox path, not
        # something another host can resolve. Export only this request-owned copy.
        mount = Path("/root/.sunday")
        if data_dir.parent != mount or not 0 < limit <= 50 * 1024**2:
            raise HTTPException(404, "没有可读取的手机暂存")
        try:
            relative = Path(path).relative_to(mount / "inbox")
            if not 2 <= len(relative.parts) <= 3 or not re.fullmatch(r"pick-[0-9]+-[0-9]+", relative.parts[0]):
                raise ValueError("不是系统选择器返回的文件")
            target = await asyncio.to_thread(_within, mount, "inbox", *relative.parts)
            info = await asyncio.to_thread(target.lstat)
            if _is_link(info) or not stat.S_ISREG(info.st_mode):
                raise ValueError("手机暂存文件不可用")
            if info.st_size > limit:
                raise HTTPException(413, "选中的文件超过此操作的大小限制")
        except (OSError, ValueError) as error:
            raise HTTPException(404, "手机暂存文件不可用") from error
        return FileResponse(target, media_type="application/octet-stream")

    return router
