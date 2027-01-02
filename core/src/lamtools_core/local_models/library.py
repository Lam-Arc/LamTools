"""Model acquisition persists the same records used by the managed runtime.

The existing Easy Net queue owns downloads; opening or leaving this page does not
start/stop transfers. Acquisition is distinct from configuration and launch.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path, PurePosixPath

from ..library.file_ops import _rename_without_replacing
from .registry_io import write_model_config
from . import online_catalog, tide_compact, hub
from .gguf_context import read_context
from .file_verification import Verification, stamp_path

MODEL_SUFFIXES = {".gguf", ".strata", ".safetensors", ".onnx", ".bin", ".pt", ".pth"}


def ref_for(path: Path) -> str:
    prefix = "gguf" if path.suffix.casefold() == ".gguf" else "local"
    return prefix + "-" + hashlib.sha256(os.path.normcase(str(path.resolve())).encode()).hexdigest()[:20]


def number(value):
    try:return max(0,int(value)) if value is not None else None
    except (TypeError,ValueError):return None


def normalized(path):
    return os.path.normcase(os.path.normpath(str(path)))


def lookup(records: dict, path: Path) -> str | None:
    target = normalized(path)
    return next((key for key, item in records.items() if item.get("path") and normalized(item["path"]) == target), None)


def persist(manager, records):
    write_model_config(manager.file, json.dumps(records, ensure_ascii=False))


def verified_digest(manager, path):
    try:
        return Verification(manager._registry().get("_tide_verified_files_v1", {}).get("files")).known(stamp_path(path))
    except OSError:
        return None


def pinned_existing(manager, details, file):
    """Reuse only byte-identified managed assets, no filename-only equivalence."""
    digest = file.get("sha256")
    if not digest:
        return None
    m = next((m for m in (tide_compact.MODEL,tide_compact.PLE,tide_compact.VISION_SOURCE,*tide_compact.TOKENIZER,*hub.MODELS.values(),*hub.RECOMMENDATION_MODELS.values())
              if m.digest==digest and m.size==file.get("bytes")),None)
    if not m:
        # Existing acquired online artifacts carry an exact pinned origin and SHA.
        for record in manager._registry().values():
            for row in record.get("assetFiles", []):
                if row.get("sha256")==digest and row.get("bytes")==file.get("bytes"):
                    candidate=Path(row["path"])
                    if candidate.is_file() and candidate.stat().st_size==file["bytes"] and verified_digest(manager,candidate)==digest:
                        return candidate
        return None
    possible=[]
    if m.repo==tide_compact.REPO:
        possible.extend(tide_compact.candidates(manager.weights,None,(manager.root/"models",)).get(m.filename,[]))
    else:
        possible.append(hub.destination(manager.weights,m))
    for rec in manager._registry().values():
        if rec.get("path") and (rec.get("strata_digest")==digest or rec.get("hf") in hub.MODELS and hub.MODELS[rec["hf"]].digest==digest):
            possible.append(Path(rec["path"]))
    return next((p for p in possible if p.is_file() and p.stat().st_size==m.size and verified_digest(manager,p)==digest),None)


def split_group(path:Path):
    match=re.match(r"^(.*)-(\d+)-of-(\d+)\.gguf$",path.name,re.I)
    if not match:return path,[path]
    prefix,_,total=match.groups()
    count=int(total)
    if count<1 or count>10000:raise ValueError("GGUF 分片数量无效。")
    paths=[path.with_name(f"{prefix}-{i:0{len(match.group(2))}d}-of-{total}.gguf") for i in range(1,count+1)]
    if not all(f.is_file() for f in paths):raise ValueError("GGUF 分片尚不完整。")
    return paths[0],paths


def enrich(manager, ref, row):
    item=dict(row)
    if not item.get("path") and ref==tide_compact.REF:
        storage=Path(row.get("storage") or manager.weights)
        candidates=tide_compact.candidates(storage).get(tide_compact.MODEL.filename,[])
        existing=next((path for path in candidates if tide_compact.matches(path,tide_compact.MODEL)),None)
        if existing:
            item["path"]=str(existing)
            item["bytes"]=existing.stat().st_size
            item.setdefault("strata_digest",tide_compact.MODEL.digest)
    if item.get("path") and item.get("bytes") is None:
        try:item["bytes"]=Path(item["path"]).stat().st_size
        except OSError:pass
    return item


def artifact(path: Path) -> dict:
    if not path.is_file():
        raise ValueError("所选模型文件不存在。")
    cap = {}
    if path.suffix.casefold() == ".gguf":
        from .runtime import _read_gguf
        _read_gguf(str(path))
        cap = read_context(path).public()
        engine = "llama"
    elif path.suffix.casefold() == ".strata":
        tide_compact.import_path(str(path))
        engine = "strata"
    else:
        engine = "unconfigured"
    return {"name": path.stem, "path": str(path), "engine": engine, "bytes": path.stat().st_size,
            "configured": False, "acquisition": "imported", **cap}


def scan(paths: list[Path]) -> list[Path]:
    found = {}
    for path in paths:
        if path.is_file():
            if path.suffix.casefold() in MODEL_SUFFIXES:
                found[normalized(path)] = path
        elif path.is_dir():
            for root, _, files in os.walk(path, followlinks=False):
                for file in files:
                    candidate = Path(root) / file
                    if candidate.suffix.casefold() in MODEL_SUFFIXES:
                        found[normalized(candidate)] = candidate
    return sorted(found.values(), key=lambda p: str(p).casefold())


async def import_files(manager, paths: list[str]) -> dict:
    found = await asyncio.to_thread(scan, [Path(p).resolve() for p in paths])
    imported, errors = [], []
    for path in found:
        try:
            path = path.resolve()
            path, group=await asyncio.to_thread(split_group,path) if path.suffix.casefold()==".gguf" else (path,[path])
            metadata = await asyncio.to_thread(artifact, path)
            if len(group)>1:
                metadata["assetFiles"]=[{"path":str(f),"bytes":f.stat().st_size} for f in group]
                metadata["bytes"]=sum(f.stat().st_size for f in group)
            records = manager._registry()
            key = lookup(records, path)
            if key is None and path.suffix.casefold()==".strata":
                digest=verified_digest(manager,path)
                if digest:
                    key=next((r for r,v in records.items() if v.get("strata_digest")==digest or r==tide_compact.REF and digest==tide_compact.MODEL.digest),None)
            key=key or ref_for(path)
            if key not in records:
                records[key] = {**metadata, "ref": key}
                persist(manager, records)
            imported.append(key)
        except (OSError, ValueError) as exc:
            errors.append({"path": str(path), "message": str(exc)})
    return {"imported": list(dict.fromkeys(imported)), "errors": errors}


def _target(base, relative: str) -> Path:
    parts = PurePosixPath(relative).parts
    if not parts or PurePosixPath(relative).is_absolute() or any(p in ("..", ".") or "\\" in p or ":" in p for p in parts):
        raise ValueError("仓库文件路径无效。")
    target = base.joinpath(*parts).resolve()
    if not target.is_relative_to(base.resolve()):
        raise ValueError("仓库文件路径超出所选目录。")
    return target


def _queue_rows(reply):
    rows = reply.get("tasks") if isinstance(reply, dict) else None
    if not isinstance(rows, list) or not all(isinstance(x, dict) and isinstance(x.get("gid"), str) for x in rows):
        raise ValueError("下载任务列表返回无效，未重复提交。")
    return rows


def _queued_asset(tasks, asset):
    # Use the same identity for normal admission and recovery after losing a receipt.
    target = Path(asset["path"])
    return next((x for x in reversed(list(tasks)) if x.get("source") == "model"
                 and x.get("filename") == target.name and normalized(x.get("directory")) == normalized(target.parent)
                 and x.get("sha256") == asset.get("sha256") and x.get("status") != "removed"), None)


async def enqueue(manager, source: dict, files: list[str], primary: str) -> dict:
    if manager.download_call is None:
        raise ValueError("统一下载服务未就绪，请确认 Easy Net 已启用后重试。")
    details = await online_catalog.detail(source["provider"], source["repo"], source.get("revision"))
    available = {x["path"]: x for x in details["files"]}
    if primary not in files or any(f not in available for f in files):
        raise ValueError("请选择当前版本中的实际文件，未开始下载。")
    match=re.match(r"^(.*)-(\d+)-of-(\d+)\.gguf$",primary,re.I)
    if match:
        prefix,index,total=match.groups()
        count=int(total)
        if count<1 or count>10000:
            raise ValueError("GGUF 分片数量无效。")
        group=[f"{prefix}-{i:0{len(index)}d}-of-{total}.gguf" for i in range(1,count+1)]
        if primary!=group[0] or any(f not in files for f in group):
            raise ValueError("请选择完整 GGUF 分片，并使用第一个分片作为主文件。")
    root = manager.weights / "online" / details["provider"]
    base = _target(root, details["repo"] + "/" + details["revision"])
    main = pinned_existing(manager,details,available[primary]) or _target(base,primary)
    records = manager._registry()
    key = lookup(records, main)
    if available[primary].get("sha256")==tide_compact.MODEL.digest and tide_compact.REF in records:
        key=tide_compact.REF
    if not key:
        key=next((r for r,v in records.items() if v.get("source")=={k:details[k] for k in ("provider","repo","revision","url")} and v.get("path")==str(main)),None)
    key=key or ref_for(main)
    entry = records.get(key, {})
    suffix = main.suffix.casefold()
    paths = []
    for filename in dict.fromkeys(files):
        file = available[filename]
        existing = pinned_existing(manager,details,file)
        target = existing or _target(base, filename)
        paths.append({"path": str(target), "repositoryPath": filename, "bytes": file.get("bytes"),
                      "sha256": file.get("sha256"), "url": file["url"], "gid": None, "reused":bool(existing)})
    if entry.get("configured") and all(row["reused"] for row in paths):
        return {"ref": key, "files": entry.get("assetFiles", paths)}
    prev = {item["path"]: item for item in entry.get("assetFiles", [])}
    for row in paths:
        old = prev.get(row["path"])
        if old:
            row["gid"] = old.get("gid")
    record = {**entry, "ref": key, "path": str(main), "name": main.stem,
              "engine": "llama" if suffix == ".gguf" else "strata" if suffix == ".strata" else "unconfigured",
              "configured": entry.get("configured", False), "acquisition": "downloading", "assetFiles": paths,
              "source": {k: details[k] for k in ("provider", "repo", "revision", "url")},
              "contextNative": details.get("nativeContext"), "bytes": available[primary].get("bytes")}
    recommendation=next((r for r in hub.hardware_recommendations(manager._recommendation_device())
        if r["repo"]==details["repo"] and r["filename"]==primary and r["revision"]==details["revision"]),None)
    if recommendation and recommendation["backend"] in ("cpu","vulkan"):
        record.update(recommendedBackend=("cpu" if manager.cpu_only or not manager.device.get("vulkan") else recommendation["backend"]),recommendedContext=recommendation["context"])
    records[key] = record
    persist(manager, records)
    # Record the GID after every successful queue admission. Leaving or restarting
    # Sunday does not cancel work; retries reattach by the same file identity.
    for row in paths:
        target = Path(row["path"])
        if row.get("gid") or row.get("reused"):
            continue
        snapshot = await manager.download_call("transfer.list", {})
        existing = _queued_asset(_queue_rows(snapshot), row)
        if existing:
            row["gid"] = existing["gid"]
        elif target.is_file():
            # A pre-existing file is a local asset; don't overwrite it or label
            # it a completed network transfer. The user can import it directly.
            row["issue"] = "目标文件已存在，请导入本机文件，无需重复下载。"
        else:
            payload = {"url": row["url"], "directory": str(target.parent), "filename": target.name, "source": "model"}
            if row["sha256"]:
                payload["sha256"] = row["sha256"]
            try:
                result = await manager.download_call("transfer.add", payload)
                row["gid"] = result["gid"]
            except (ValueError, OSError, RuntimeError, KeyError) as exc:
                row["issue"] = str(exc)
        records = manager._registry()
        records[key]["assetFiles"] = paths
        persist(manager, records)
    return {"ref": key, "files": paths}


def _asset_size(path: Path) -> int | None:
    # A move or removal may race a status poll; disappearance is a missing file.
    try:
        return path.stat().st_size if path.is_file() else None
    except FileNotFoundError:
        return None


def _asset_sizes(assets: list[dict]) -> list[int | None]:
    return [_asset_size(Path(asset["path"])) for asset in assets]


async def snapshot(manager) -> list[dict]:
    # Status is polled from the model picker and library. Keep slow filesystem
    # probes off Core's loop; queue reconciliation and registry writes remain
    # on the owning loop with their existing freshness checks.
    records = await asyncio.to_thread(manager._registry)
    pending = any(row.get("acquisition") in ("downloading","interrupted") for row in records.values())
    tasks = None
    if pending and manager.download_call is not None:
        try:
            reply = await manager.download_call("transfer.list", {})
            tasks = {x["gid"]: x for x in _queue_rows(reply)}
        except (OSError, ValueError, RuntimeError, TimeoutError):
            pass
    result = []
    for key, row in reversed(list(records.items())):
        if not row.get("name"):
            continue
        # The queue can accept a file before its receipt is persisted (e.g.
        # an interrupted app). Reattach only the exact matching task, never
        # add another download here or infer completion from a local filename.
        if (row.get("acquisition") in ("downloading", "interrupted") and tasks is not None
                and not manager.library_lock.locked()):
            restored = []
            for asset in row.get("assetFiles", []):
                task = _queued_asset(tasks.values(), asset) if not asset.get("gid") and not asset.get("reused") else None
                recovered = dict(asset)
                if task:
                    recovered["gid"] = task["gid"]
                    recovered.pop("issue", None)
                restored.append(recovered)
            if restored != row.get("assetFiles", []):
                latest = manager._registry()
                if key in latest and latest[key].get("acquisition") in ("downloading", "interrupted") and latest[key].get("assetFiles") == row.get("assetFiles"):
                    latest[key].update(assetFiles=restored, acquisition="downloading")
                    persist(manager, latest)
                    row = latest[key]
        item = {**await asyncio.to_thread(enrich, manager, key, row), "ref": key, "configured": row.get("configured", bool(row.get("model")))}
        item["files"] = []
        if ref_move:=manager.library_moves.get(key):
            item["migration"]={k:v for k,v in ref_move.items() if k!="task"}
        if row.get("acquisition") in ("downloading","interrupted") and tasks is not None:
            all_ready = True
            for asset in row.get("assetFiles", []):
                task = tasks.get(asset.get("gid"))
                path = Path(asset["path"])
                size = await asyncio.to_thread(_asset_size, path) if asset.get("reused") or task and task.get("status") == "complete" else None
                received = size is not None and (asset.get("bytes") is None or size == asset["bytes"])
                all_ready = all_ready and received
                # Only a successful queue snapshot with no admission in progress
                # proves an unassigned task needs a retry. An offline queue is unknown.
                not_admitted = not task and not asset.get("gid") and not asset.get("reused") and not manager.library_lock.locked()
                status = "complete" if received else "error" if not_admitted or task and task.get("status") == "complete" else task.get("status") if task else "unknown"
                item["files"].append({**asset, "status": status,
                                      "completedBytes": number(task.get("completedLength")) if task else asset.get("bytes") if received else None,
                                      "totalBytes": (number(task.get("totalLength")) or asset.get("bytes")) if task else asset.get("bytes"),
                                      "bytesPerSecond": number(task.get("downloadSpeed")) if task else None,
                                      "error": ("下载文件丢失或实际大小不匹配。" if task and task.get("status") == "complete" and not received else task.get("errorText")) if task else (asset.get("issue") or "下载任务未登记，可重新加入。" if not_admitted else asset.get("issue"))})
            if all_ready and row.get("assetFiles"):
                try:
                    meta = await asyncio.to_thread(artifact, Path(row["path"]))
                    updates = {**meta, "configured":item["configured"], "acquisition": "ready"}
                    if row.get("recommendedContext") and meta.get("contextMax") and row["recommendedContext"]>meta["contextMax"]:
                        updates["recommendedContext"]=None
                except (ValueError, OSError) as exc:
                    updates = {"acquisition":"error", "issue":str(exc)}
                latest = manager._registry()
                if key in latest and latest[key].get("acquisition") in ("downloading","interrupted") and latest[key].get("assetFiles")==row.get("assetFiles"):
                    latest[key].update(updates)
                    persist(manager, latest)
                    item.update(latest[key])
        if row.get("acquisition") in ("downloading","interrupted") and tasks is not None and item.get("acquisition") not in ("ready","error"):
            terminal={"error","removed"}
            if item["files"] and all(f.get("status") in terminal|{"complete"} for f in item["files"]) and any(f.get("status") in terminal for f in item["files"]):
                latest=manager._registry()
                if key in latest and latest[key].get("acquisition") in ("downloading", "interrupted") and latest[key].get("assetFiles")==row.get("assetFiles"):
                    latest[key]["acquisition"]="interrupted";persist(manager,latest);item["acquisition"]="interrupted"
        if row.get("acquisition") in ("downloading","interrupted") and tasks is None:
            item["transferUnknown"] = True
        if item.get("acquisition") == "ready":
            item["files"]=[]
            assets = item.get("assetFiles", [])
            sizes = await asyncio.to_thread(_asset_sizes, assets) if assets else []
            for asset, actual in zip(assets, sizes):
                complete=actual is not None and (asset.get("bytes") is None or actual==asset["bytes"])
                item["files"].append({**asset,"status":"complete" if complete else "missing",
                    "completedBytes":actual if complete else None,"totalBytes":asset.get("bytes") if asset.get("bytes") is not None else actual})

        primary_missing = False
        if (row.get("engine") != "external" and row.get("path")
                and row.get("acquisition") != "downloading"
                and not (manager.active and manager.active.get("ref") == key)
                and not (manager.loading and manager.loading.get("ref") == key)):
            primary_missing = not await asyncio.to_thread(Path(row["path"]).is_file)
        if row.get("engine") == "external":
            item["runtimeState"] = "external"
        elif manager.active and manager.active.get("ref") == key:
            item["runtimeState"] = "running"
        elif manager.loading and manager.loading.get("ref") == key:
            item["runtimeState"] = "loading"
        elif primary_missing:
            item["runtimeState"] = "missing"
        elif item["configured"]:
            item["runtimeState"] = "stopped"
        else:
            item["runtimeState"] = "unconfigured"
        result.append(item)
    return result


def _entry(manager, ref):
    records = manager._registry()
    if ref not in records:
        raise ValueError("模型记录不存在。")
    return records, enrich(manager,ref,records[ref])


async def transfer(manager, ref, gid, operation):
    _, row = _entry(manager, ref)
    if operation not in ("pause", "resume", "cancel", "retry") or not any(x.get("gid") == gid and gid for x in row.get("assetFiles", [])):
        raise ValueError("请选择此模型的真实下载任务。")
    if manager.download_call is None:
        raise ValueError("下载中心不可用。")
    await manager.download_call("transfer.action", {"gid": gid, "action": operation})
    if operation in ("retry","resume") and row.get("acquisition")!="downloading":
        records=manager._registry();records[ref]["acquisition"]="downloading";persist(manager,records)
    return {"busy": False, "ref": ref, "gid": gid}


def _stopped(manager, ref, row):
    if (manager.library_moves.get(ref,{}).get("state")=="moving"
            or manager.active and manager.active.get("ref") == ref
            or manager.worker and not manager.worker.done()
            or row.get("acquisition") == "downloading"):
        raise ValueError("请先完成或停止此模型的运行和下载。")


def _registered_paths(row):
    if row.get("assetFiles"):
        return [Path(x["path"]) for x in row["assetFiles"]]
    return [Path(row["path"])] if row.get("path") else []


def paths_for(row):
    return [path.resolve() for path in _registered_paths(row)]


def _unchanged_location(path: Path) -> bool:
    # Imports are canonicalized when registered. A later link/junction in
    # either the filename or its parent is not authorization to mutate the
    # newly resolved target, even if its size and stamp are otherwise valid.
    return not path.is_symlink() and normalized(path.absolute()) == normalized(path.resolve())


def removable(records, ref, row):
    shared = {normalized(p) for key, item in records.items() if key != ref for p in paths_for(item)}
    # Runtime-only companions (for example mmproj) can be referenced without
    # appearing in assetFiles. A different model's primary path counts too.
    shared.update(normalized(Path(item[field]).resolve()) for key, item in records.items()
                  if key != ref for field in ("path", "mmproj") if item.get(field))
    # Reused verified companion files also belong to the engine's shared cache.
    shared.update(normalized(asset["path"]) for asset in row.get("assetFiles",[]) if asset.get("reused") and asset.get("path")!=row.get("path"))
    independent = []
    for path in _registered_paths(row):
        resolved = path.resolve()
        if normalized(resolved) in shared:
            continue
        if normalized(path.absolute()) != normalized(resolved) or not _unchanged_location(path):
            raise ValueError("模型文件路径已被链接或重定向，未删除或移动文件。请重新登记模型。")
        independent.append(resolved)
    return independent


async def remove_library_entry(manager, ref, delete_files=False):
    """Discard interrupted online files only after proving queue ownership and inactivity."""
    records, row = _entry(manager, ref)
    _stopped(manager, ref, row)
    if not delete_files or row.get("acquisition") != "interrupted":
        return remove(manager, ref, delete_files)
    if manager.download_call is None:
        raise ValueError("下载状态无法确认，请恢复下载中心后重试。")
    tasks = _queue_rows(await manager.download_call("transfer.list", {}))
    # Re-read under the same library/runtime locks after the asynchronous snapshot.
    latest, current = _entry(manager, ref)
    if latest != records or current != row:
        raise ValueError("模型记录已变化，请刷新后重试。")
    terminal = {"error", "removed", "complete"}
    allowed = set(removable(records, ref, row))
    files, unowned, retire = [], [], []
    for asset in row.get("assetFiles", []):
        path = Path(asset["path"])
        if asset.get("reused") or path not in allowed:
            continue
        sidecar = path.with_name(path.name + ".aria2")
        matching = [task for task in tasks if task.get("filename") == path.name
                    and normalized(task.get("directory")) == normalized(path.parent)]
        if any(task.get("status") not in terminal for task in matching):
            raise ValueError("此文件仍有下载任务，请先取消下载后重试。")
        gid = asset.get("gid")
        if not gid:
            # A failed admission may have encountered someone else's pre-existing file.
            # Do not infer ownership from the target path or attempt to delete it.
            unowned.extend(str(p) for p in (path, sidecar) if p.exists() or p.is_symlink())
            continue
        owned = [task for task in matching if task.get("gid") == gid
                 and task.get("source") == "model" and (task.get("sha256") or "") == (asset.get("sha256") or "")]
        if len(owned) != 1 or owned[0].get("backend") == "pinned_http":
            raise ValueError("无法确认此文件的下载归属，未删除文件。")
        if any(task.get("gid") != gid and task.get("status") != "complete" and not task.get("discarded")
               for task in matching):
            raise ValueError("此文件还有其他可恢复的下载任务，未删除文件。")
        retire.append({key: owned[0].get(key) for key in ("gid", "directory", "filename", "sha256")})
        # Sidecar belongs to ordinary aria2 model acquisition, not a shared pinned cache.
        # Apply exactly the same canonical-location and identity guard as normal deletion.
        if not _unchanged_location(path) or not _unchanged_location(sidecar):
            raise ValueError("模型文件路径已被链接或重定向，未删除文件。")
        shared = {normalized(p) for key, other in records.items() if key != ref for p in paths_for(other)}
        shared.update(normalized(Path(other[field]).resolve()) for key, other in records.items()
                      if key != ref for field in ("path", "mmproj") if other.get(field))
        files.append(path)
        if normalized(sidecar.resolve()) not in shared and not any(
            task.get("filename") == sidecar.name and normalized(task.get("directory")) == normalized(sidecar.parent)
            for task in tasks
        ):
            files.append(sidecar)
    # Capture identities before crossing into the separate download controller.
    # No stale/restarted task may write into the paths after it acknowledges discard.
    identities = {}
    for path in files:
        try:
            identities[path] = stamp_path(path)
        except FileNotFoundError:
            continue
    for task in retire:
        reply = await manager.download_call("transfer.action", {**task, "action": "discard_model"})
        if not isinstance(reply, dict) or reply.get("discarded") != task["gid"]:
            raise ValueError("下载任务未确认停止恢复，未删除文件。")
    latest, current = _entry(manager, ref)
    if latest != records or current != row:
        raise ValueError("模型记录已变化，请刷新后重试。")
    for path, stamp in identities.items():
        if not _unchanged_location(path) or stamp_path(path) != stamp:
            raise ValueError("模型文件已变化，未删除文件。")
    # Paths not present initially must never be deleted if another owner creates them.
    result = remove(manager, ref, True, files_override=list(identities))
    if unowned:
        result["retainedCopies"] = list(dict.fromkeys(result.get("retainedCopies", []) + unowned))
    return result


def remove(manager, ref, delete_files=False, *, files_override=None):
    records, row = _entry(manager, ref)
    _stopped(manager, ref, row)
    # Legacy runtime records without an explicit path are only removed from the
    # library. Never infer which shared global weight files should be deleted.
    files = (files_override if files_override is not None else removable(records, ref, row)) if delete_files else []
    if any(p.exists() and not p.is_file() for p in files):
        raise ValueError("模型路径已改变，未删除文件。")
    # Persist the removal before deleting any weights. A failed atomic
    # registry write must leave the original model usable.
    stamps = {}
    retained = []
    for path in dict.fromkeys(files):
        try:
            stamps[path] = stamp_path(path)
        except FileNotFoundError:
            continue
        except OSError:
            retained.append(str(path))
    records.pop(ref)
    persist(manager, records)
    deleted = []
    for path, stamp in stamps.items():
        try:
            if not _unchanged_location(path) or not stamp.file_id or stamp_path(path) != stamp:
                retained.append(str(path))
                continue
            path.unlink()
            deleted.append(str(path))
        except FileNotFoundError:
            continue
        except OSError:
            retained.append(str(path))
    return {"busy": False, "removed": ref, "deleted": deleted,
            **({"retainedCopies": retained} if retained else {})}


def begin_move(manager,ref,directory):
    records,row=_entry(manager,ref)
    _stopped(manager,ref,row)
    files=removable(records,ref,row)
    if not files or any(not p.is_file() for p in files):
        raise ValueError("模型文件缺失，无法移动。")
    progress={"state":"moving","completedBytes":0,"totalBytes":sum(p.stat().st_size for p in files)}
    manager.library_moves[ref]=progress
    async def work():
        try:
            result=await move(manager,ref,directory,progress=progress)
            progress.update(state="complete",**result)
        except (OSError,ValueError,KeyError) as exc:
            progress.update(state="error",issue=str(exc))
    progress["task"]=asyncio.create_task(work())
    return {"busy": False, "ref":ref,"moving":True}


async def move(manager, ref, directory, *, progress=None):
    records, row = _entry(manager, ref)
    if progress is None:
        _stopped(manager, ref, row)
    srcs = removable(records,ref,row)
    if not srcs or row.get("path") and normalized(row["path"]) not in {normalized(p) for p in srcs}:
        raise ValueError("模型包含共享文件或没有独立文件路径。请保留共享文件。")
    directory = Path(directory).resolve()
    if not directory.is_dir():
        raise ValueError("请选择现有文件夹。")
    common = Path(os.path.commonpath([p.parent for p in srcs]))
    targets = [directory / p.relative_to(common) for p in srcs]
    if any(not p.is_file() for p in srcs):
        raise ValueError("有模型文件缺失，未移动。")
    if any(b.exists() or a == b for a,b in zip(srcs,targets)):
        raise ValueError("目标已有同名文件，未移动。")
    source_stamps = {src: stamp_path(src) for src in srcs}

    def copy():
        created={}
        staged=[]
        try:
            for src,target in zip(srcs,targets):
                target.parent.mkdir(parents=True,exist_ok=True)
                with src.open("rb") as inp, tempfile.NamedTemporaryFile(dir=target.parent,prefix=".sunday-moving-",delete=False) as out:
                    part=Path(out.name)
                    staged.append(part)
                    while chunk:=inp.read(4*1024*1024):
                        out.write(chunk)
                        if progress is not None:
                            progress["completedBytes"]+=len(chunk)
                    out.flush()
                    os.fsync(out.fileno())
                if part.stat().st_size != src.stat().st_size:
                    raise OSError("模型文件复制不完整")
                if target.exists():
                    raise OSError("目标文件已存在")
                before_publish = stamp_path(part)
                _rename_without_replacing(part,target)
                staged.remove(part)
                # Track each published copy before moving to the next file.
                created[target] = None
                published = stamp_path(target)
                # Rename may change ctime/change time, but not file identity,
                # size or the last content-write timestamp.
                if (target.is_symlink() or not before_publish.file_id
                        or published[:5] != before_publish[:5]):
                    raise OSError("模型迁移目标文件已变化，原文件保留。")
                created[target] = published
            return created
        except BaseException:
            retained = []
            for src, target in zip(srcs, targets):
                if target not in created:
                    continue
                try:
                    stamp = created[target]
                    if (stamp is None or not stamp.file_id or target.is_symlink()
                            or stamp_path(target) != stamp or stamp_path(src) != source_stamps[src]):
                        retained.append(str(target))
                        continue
                    target.unlink()
                except FileNotFoundError:
                    if target.exists() or target.is_symlink():
                        retained.append(str(target))
                except OSError:
                    retained.append(str(target))
            for part in staged:
                try:
                    part.unlink(missing_ok=True)
                except OSError:
                    retained.append(str(part))
            if progress is not None and retained:
                progress["retainedCopies"] = retained
            raise
    copied = await asyncio.to_thread(copy)
    try:
        mapping={normalized(a): str(b) for a,b in zip(srcs,targets)}
        latest=manager._registry()
        current=latest[ref]
        if enrich(manager,ref,current) != row:
            raise ValueError("模型记录已变化，原文件保留。")
        if set(removable(latest, ref, current)) != set(srcs) or any(
                stamp_path(src) != source_stamps[src] for src in srcs):
            raise ValueError("迁移期间模型源文件已变化，原文件保留。")
        if any(stamp_path(target) != copied[target] for target in targets):
            raise ValueError("迁移目标文件已变化，原文件保留。")
        current.update(row)
        if current.get("path"):
            current["path"]=mapping[normalized(current["path"])]
        if current.get("hf"):
            current["relocated"]=True
        if current.get("mmproj"):
            current["mmproj"] = mapping.get(normalized(current["mmproj"]), current["mmproj"])
        for asset in current.get("assetFiles", []):
            asset["path"]=mapping.get(normalized(asset["path"]),asset["path"])
        # Commit only when the new copy is ready; if deleting an old copy fails,
        # the registry still points at complete files, and the residue is reported.
        persist(manager,latest)
    except (OSError, ValueError, KeyError):
        # The atomic registry write may have failed, or the record changed
        # during copying. Never remove data that is now registered, was
        # replaced externally, or no longer has its original intact.
        retained = []
        try:
            actual = manager._registry()
            referenced = {normalized(path) for item in actual.values() for path in paths_for(item)}
            referenced.update(normalized(Path(item[field]).resolve()) for item in actual.values()
                              for field in ("path", "mmproj") if item.get(field))
        except (OSError, ValueError, KeyError, TypeError):
            referenced = None
        for src, target in zip(srcs, targets):
            try:
                if (referenced is None or normalized(target.resolve()) in referenced
                        or target.is_symlink() or stamp_path(src) != source_stamps[src]
                        or stamp_path(target) != copied[target] or not copied[target].file_id):
                    retained.append(str(target))
                    continue
                target.unlink()
            except OSError:
                retained.append(str(target))
        if progress is not None:
            progress["retainedCopies"] = retained
        raise
    residue=[]
    for src, target in zip(srcs, targets):
        try:
            # Registry commit does not authorize deleting a replacement source,
            # or the last intact copy if the destination changed afterwards.
            if (not _unchanged_location(src) or not _unchanged_location(target) or not source_stamps[src].file_id
                    or stamp_path(src) != source_stamps[src] or stamp_path(target) != copied[target]):
                residue.append(str(src))
                continue
            src.unlink()
        except OSError:
            residue.append(str(src))
    return {"ref":ref,"path":current.get("path"),"retainedCopies":residue}


async def connect(manager, port, models):
    from .runtime import discover_details
    live, capabilities=await discover_details(port)
    if not models or any(model not in live for model in models):
        raise ValueError("服务模型列表已变化，请重新检测。")
    records=manager._registry()
    refs=[]
    for model in dict.fromkeys(models):
        ref="external-"+hashlib.sha256(f"{port}:{model}".encode()).hexdigest()[:20]
        records[ref]={"ref":ref,"name":model,"model":model,"port":port,"engine":"external",
                      "configured":True,"acquisition":"connected", **({"capability": capabilities[model]} if model in capabilities else {})}
        refs.append(ref)
    persist(manager,records)
    return {"busy": False, "imported":refs,"capabilities":{model:capabilities[model] for model in models if model in capabilities}}
