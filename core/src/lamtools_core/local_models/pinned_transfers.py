"""Supervise the pinned HTTP body workers belonging to existing Download Center rows."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from contextlib import suppress
from pathlib import Path
from typing import Awaitable, Callable, TypedDict
from weakref import WeakValueDictionary

import httpx

from . import hf_download


log=logging.getLogger(__name__)


class PinnedSpec(TypedDict, total=False):
    source: str
    kind: str
    key: str
    title: str
    destination: str
    sha256: str
    expected_bytes: int | None
    max_bytes: int


class TransferRemoved(ValueError):
    """The user explicitly ended this transfer from the Download Center."""


class CompletedAssetInvalid(ValueError):
    """The completed file no longer matches its immutable download identity."""


class PinnedTransfers:
    def __init__(self, call, *, resolve=None, poll_seconds: float = .35):
        self._call = call
        self._resolve = resolve
        self._poll_seconds = poll_seconds
        # Transient workers and explicitly supplied recipes; the existing
        # controller owns the only persisted queue, identity and lifecycle.
        self._running: dict[str, tuple[int, asyncio.Task]] = {}
        self._recipes: dict[tuple[str, ...], Callable[..., Awaitable[Path]]] = {}
        self._pump_task: asyncio.Task | None = None
        self._controls: WeakValueDictionary = WeakValueDictionary()
        self._waiters: dict[asyncio.Task, PinnedSpec] = {}
        self._waiter_errors: dict[asyncio.Task, tuple[str, int, hf_download.Limited]] = {}
        self.sources = hf_download.Sources()

    @staticmethod
    def _fingerprint(path: Path):
        if os.name == "nt":
            from .file_verification import stamp_path
            mark = stamp_path(path)
            return [str(x) for x in mark] if mark.reusable else None
        stat = path.stat()
        return [str(x) for x in ("posix", stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)]

    async def _completed(self, target: Path, row) -> Path:
        if not target.is_file():
            raise CompletedAssetInvalid("已完成下载的本机文件不再可用。")
        receipt = self._fingerprint(target)
        if receipt is not None and row.get("fingerprint") == receipt:
            return target
        def actual_sha():
            with target.open("rb") as file:
                return hashlib.file_digest(file,"sha256").hexdigest()
        size = target.stat().st_size
        invalid = (size > int(row["max_bytes"])
                   or (row.get("expected_bytes") is not None and size != row["expected_bytes"])
                   or await asyncio.to_thread(actual_sha) != row["sha256"])
        if receipt is not None and self._fingerprint(target) != receipt:
            raise ValueError("资源校验未通过。")
        if invalid:
            raise CompletedAssetInvalid("资源校验未通过。")
        return target

    def start(self) -> None:
        if self._pump_task is None or self._pump_task.done():
            self._pump_task = asyncio.create_task(self._pump(), name="download-center-pinned-driver")

    async def close(self) -> None:
        if self._pump_task is not None:
            self._pump_task.cancel()
            await asyncio.gather(self._pump_task, return_exceptions=True)
            self._pump_task = None
        workers = [task for _, task in self._running.values()]
        for task in workers:
            if not task.cancelling():
                task.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        self._running.clear()
        self._recipes.clear()

    @staticmethod
    def _key(value, path: Path) -> tuple[str, ...]:
        recipe = value.get("recipe") or value
        return tuple(str(x) for x in (value["source"], recipe["kind"], recipe["key"], path.absolute(), value["sha256"]))

    async def cancel(self, spec: PinnedSpec) -> bool:
        """Explicit caller button only. Locate and cancel, never create a row."""
        path = Path(spec["destination"]).absolute()
        key = self._key(spec,path)
        lock = self._controls.setdefault(key,asyncio.Lock())
        async with lock:
            row = await self.find(spec)
            if not row or row.get("status") not in ("active","waiting","paused","recoverable","error"):
                return False
            try:
                await self._call("transfer.action", {"gid": row["gid"], "action": "cancel"})
            except (ValueError, RuntimeError):
                # If the writer completed between lookup and cancel, the
                # download no longer needs stopping; the caller can still stop
                # its subsequent preparation/installation workflow.
                latest = await self.status(row["gid"])
                if latest is None or latest.get("status") in ("complete", "removed"):
                    return False
                raise
            return True

    async def cancel_waiter(self, task: asyncio.Task) -> bool:
        """Explicit model Stop can cancel its own current download, not other tasks."""
        stopped = False
        while (spec := self._waiters.get(task)) is not None:
            stopped = await self.cancel(spec) or stopped
            # user:“优化现有的，但是不加新功能”+(查询期间启动流程进入下一文件时，继续停止该文件。)
            if self._waiters.get(task) is spec:
                break
        return stopped

    async def _accept(self, metadata: dict, target: Path) -> dict:
        row = await self._call("asset.reserve", dict(metadata, filename=target.name, directory=str(target.parent)))
        status = row["status"]
        if status in ("paused", "recoverable"):
            await self._call("transfer.action", {"gid":row["gid"],"action":"resume"})
        elif status in ("error", "removed"):
            await self._call("transfer.action", {"gid":row["gid"],"action":"retry"})
        return row

    async def enqueue(self, spec: PinnedSpec, run, *, repair_generation: int | None = None) -> dict:
        """Reserve one real row and hand its writer to the existing queue."""
        target = Path(spec["destination"]).absolute()
        metadata = {k: v for k,v in spec.items() if k != "destination"}
        if repair_generation is not None:
            metadata["repair_generation"] = repair_generation
        # Bind before reserve: the already-running pump can claim the row as
        # soon as that RPC is drained, before this waiter resumes.
        key = self._key(spec, target)
        lock = self._controls.setdefault(key,asyncio.Lock())
        async with lock:
            self._recipes[key] = run
            reservation = asyncio.create_task(self._accept(metadata,target))
            try:
                row = await asyncio.shield(reservation)
            except asyncio.CancelledError:
                # A sent reserve can complete after the view went away.
                # Drain before releasing the control lock to explicit Cancel.
                await asyncio.gather(reservation,return_exceptions=True)
                raise
        if row["status"] != "complete":
            self.start()
        return row

    async def find(self, spec: PinnedSpec) -> dict | None:
        path = os.path.normcase(str(Path(spec["destination"]).absolute()))
        snapshot = await self._call("transfer.list", {})
        return next((row for row in snapshot.get("tasks", []) if row.get("source") == spec["source"]
                     and row.get("sha256") == spec["sha256"] and row.get("backend") == "pinned_http"
                     and os.path.normcase(str(Path(row.get("directory", "")) / row.get("filename", ""))) == path), None)

    async def status(self, gid: str) -> dict | None:
        snapshot = await self._call("transfer.list", {})
        return next((r for r in snapshot.get("tasks", []) if r.get("gid") == gid), None)

    async def transfer(self, spec: PinnedSpec, run, on_progress=None, *, on_task=None) -> Path:
        waiter = asyncio.current_task()
        self._waiters[waiter] = spec
        try:
            return await self._wait(spec, run, on_progress, on_task)
        finally:
            self._waiters.pop(waiter, None)
            self._waiter_errors.pop(waiter, None)

    async def _wait(self, spec, run, on_progress, on_task) -> Path:
        target = Path(spec["destination"]).absolute()
        row = await self.enqueue(spec, run)
        gid, status = row["gid"], row["status"]
        if status == "complete":
            try:
                path = await self._completed(target, row)
            except CompletedAssetInvalid:
                # An explicit reacquisition can repair invalid managed bytes.
                # Reopen only the exact completion verified above; a newer
                # transfer must never be reset by a stale checksum failure.
                # The existing recipe owns safe staged publication, not us.
                row = await self.enqueue(spec, run, repair_generation=int(row["generation"]))
                gid, status = row["gid"], row["status"]
                if status == "complete":
                    path = await self._completed(target, row)
                else:
                    path = None
            if path is not None:
                if on_progress is not None:
                    on_progress(path.stat().st_size)
                return path
        # Only an explicit acquisition enters here. Mere status reads must use
        # transfer.list and never resume a previously paused row.
        last = None
        while True:
            row = await self.status(gid)
            if row is None:
                raise ValueError("下载任务不再可用。")
            count = int(row.get("completedLength") or 0)
            if last != count and on_progress is not None:
                on_progress(count)
            last = count
            status = row.get("status")
            if on_task is not None:
                on_task(None if status == "complete" else row)
            if status == "complete":
                return await self._completed(target, row)
            if status == "removed":
                raise TransferRemoved("下载已取消。")
            if status == "error":
                limited = self._waiter_errors.get(asyncio.current_task())
                if limited is not None and limited[:2] == (gid, row.get("generation")):
                    raise limited[2]
                raise ValueError(row.get("errorText") or "下载未完成，请到「下载」查看。")
            # Waiting also covers paused and recoverable. The real row can be
            # resumed from the Download Center without restarting this workflow.
            # Detaching this waiter alone does not change shared queue controls.
            await asyncio.sleep(self._poll_seconds)

    async def _pump(self) -> None:
        while True:
            try:
                await self._tick()
            except (RuntimeError, ValueError, OSError, TimeoutError):
                # Native service lifecycle owns making its control pipe available again.
                pass
            await asyncio.sleep(self._poll_seconds)

    async def _tick(self) -> None:
        snapshot = await self._call("transfer.list", {})
        rows = {row["gid"]:row for row in snapshot.get("tasks",[]) if "gid" in row}
        draining = False
        for gid,(generation,task) in list(self._running.items()):
            row = rows.get(gid,{})
            if row.get("status") != "active" or row.get("generation") != generation:
                if not task.done():
                    if not task.cancelling():
                        task.cancel()
                    draining = True
            if task.done():
                with suppress(asyncio.CancelledError,ValueError,RuntimeError,OSError,TimeoutError):
                    task.result()
                self._running.pop(gid,None)

        if draining:
            return
        claimed = (await self._call("asset.claim",{})).get("task")
        if not claimed:
            return
        gid, generation = claimed["gid"], claimed["generation"]
        key = self._key(claimed, Path(claimed["directory"])/claimed["filename"])
        run = self._recipes.get(key)
        failure_code = "unavailable"
        if run is None and self._resolve is not None:
            try:
                run = self._resolve(claimed)
            except Exception:
                # Claim already owns a persisted lease. Resolver failure must
                # terminate it rather than orphaning an active queue row.
                log.exception("Pinned download resolver failed: gid=%s", gid)
                failure_code = "internal"
        if run is None:
            # Even a missing recipe owns a real lease. Keep its failure receipt
            # tracked rather than blocking the pump or orphaning the active row.
            payload = {"gid":gid,"generation":generation,"event":"error",
                       "bytes":int(claimed.get("completedLength") or 0),"code":failure_code}
            self._running[gid] = (generation, asyncio.create_task(
                self._report_terminal(payload), name=f"download-center-{gid}"))
            return
        self._running[gid]=(generation,asyncio.create_task(self._worker(claimed,run),
                                                         name=f"download-center-{gid}"))

    async def _report_terminal(self, payload: dict) -> None:
        # A completed/failed body still owns its lease until the controller
        # accepts the terminal receipt. Replaying the same generation is safe:
        # the controller rejects stale reports after pause/cancel/recovery.
        delay = max(.02, self._poll_seconds)
        while True:
            try:
                await self._call("asset.report", payload)
                return
            except (RuntimeError, OSError, TimeoutError, ValueError) as error:
                if isinstance(error, ValueError) and not str(error).startswith("pinned_storage_unavailable:"):
                    raise
                # The pump checks the authoritative row and cancels this task
                # if its lease ends. No body is rerun and shutdown can cancel.
                await asyncio.sleep(delay)
                delay = min(5.0, delay * 2)

    async def _worker(self, row, run) -> None:
        base = {"gid":row["gid"],"generation":row["generation"]}
        target = Path(row["directory"])/row["filename"]
        count = int(row.get("completedLength") or 0)
        seen = count
        def report(n: int):
            nonlocal count
            count = n

        worker = None
        recipe = row.get("recipe") or {}
        route = recipe.get("origin_route") or ""
        mirror = True if route.startswith("hf-mirror:") else False if route.startswith("hf:") else None
        try:
            # user:“优化现有的，但是不加新功能”+(同一来源仍在冷却时，返回剩余时长并释放下载名额。)
            if mirror is not None and (delay := self.sources.wait(mirror)):
                # Return the remaining cooldown without occupying a download slot.
                raise hf_download.Limited(httpx.Response(429, headers={"Retry-After": str(delay)}))
            worker = asyncio.create_task(run(report))
            while not worker.done():
                if seen != count:
                    observed = count
                    try:
                        result = await self._call("asset.report",dict(base,event="progress",bytes=observed))
                        if result.get("accepted") is False:
                            return
                        seen = observed
                    except (RuntimeError, OSError, TimeoutError, ValueError) as error:
                        if isinstance(error, ValueError) and not str(error).startswith("pinned_storage_unavailable:"):
                            raise
                        # Progress is replaceable telemetry, not a reason to
                        # abort an otherwise healthy download. Retry the latest
                        # observation on the next poll, never rerun the body.
                        pass
                await asyncio.wait({worker},timeout=self._poll_seconds)
            path = Path(worker.result())
            if path.absolute() != target.absolute() or not path.is_file():
                raise ValueError("integrity")
            await self._report_terminal(dict(base,event="complete",bytes=path.stat().st_size,
                                             sha256=row["sha256"],fingerprint=self._fingerprint(path)))
            self._recipes.pop(self._key(row,target),None)
        except hf_download.Limited as error:
            if mirror is not None:
                self.sources.pause(mirror, error.delay)
            # Keep the original Retry-After for the callers already waiting on
            # this exact asset; the controller's error receipt remains unchanged.
            key = self._key(row, target)
            for waiter, spec in self._waiters.items():
                if self._key(spec, Path(spec["destination"])) == key:
                    self._waiter_errors[waiter] = (row["gid"], row["generation"], error)
            await self._report_terminal(dict(base, event="error", bytes=count, code="network"))
        except Exception as error:
            # An unexpected worker exception is a real failure, not an active
            # download. Log the exact exception locally and complete this lease
            # with an error; cancellation remains handled by the controller.
            expected=worker is not None and isinstance(error,(ValueError,RuntimeError,OSError,TimeoutError))
            code="integrity" if str(error)=="integrity" else "network" if expected else "internal"
            if not expected:
                log.exception("Pinned download worker failed: gid=%s",row["gid"])
            await self._report_terminal(dict(base,event="error",bytes=count,code=code))
        finally:
            if worker is not None and not worker.done():
                worker.cancel()
                await asyncio.gather(worker,return_exceptions=True)
