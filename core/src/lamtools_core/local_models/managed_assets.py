"""A desktop model waits on the existing Easy Net/aria2 queue; it never owns its bytes."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import os
from pathlib import Path


TransferCall = Callable[[str, dict], Awaitable[dict]]


def _directory(path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _number(value) -> int:
    try:
        return max(0, int(value))
    except (ValueError, TypeError):
        return 0


async def download_asset(call: TransferCall | None, url: str, destination: Path,
                         sha256: str, size: int, progress: Callable[[int], None],
                         *, poll_interval: float = 0.8) -> Path:
    if call is None:
        raise ValueError("统一下载服务未就绪。请打开「下载」后重试。")
    destination = destination.absolute()
    snapshot = await call("transfer.list", {})
    matches = [row for row in snapshot.get("tasks", []) if row.get("source") == "model"
               and row.get("sha256") == sha256 and row.get("filename") == destination.name
               and _directory(row.get("directory")) == _directory(destination.parent)]
    # The known last identity represents this pinned asset across UI and Core restarts.
    if matches:
        row = matches[-1]
        gid = row["gid"]
        state = row.get("status")
        if state == "complete":
            # Final verification is the caller's responsibility. A removed or
            # damaged local output may be queued again if its file is absent.
            if destination.exists():
                return destination
            row = await call("transfer.add", {"url": url, "filename": destination.name,
                     "directory": str(destination.parent), "sha256": sha256, "source": "model"})
            gid = row["gid"]
        elif state in ("recoverable", "paused"):
            if state == "recoverable":
                await call("transfer.recover", {})
            await call("transfer.action", {"gid": gid, "action": "resume"})
        elif state in ("error", "removed"):
            await call("transfer.action", {"gid": gid, "action": "retry"})
    else:
        row = await call("transfer.add", {"url": url, "filename": destination.name,
                 "directory": str(destination.parent), "sha256": sha256, "source": "model"})
        gid = row["gid"]
    while True:
        snapshot = await call("transfer.list", {})
        row = next((item for item in snapshot.get("tasks", []) if item.get("gid") == gid), None)
        if row is None:
            raise ValueError("下载任务暂不可读，请在「下载」查看状态后重试。")
        state = row.get("status")
        progress(min(99, _number(row.get("completedLength")) * 100 // max(1, size)))
        if state == "complete":
            return destination
        if state in ("error", "removed", "paused", "recoverable"):
            reason = row.get("errorText")
            if reason:
                raise ValueError(f"{reason}。已保留可续传的数据，请在「下载」重试。")
            if state == "removed":
                raise ValueError("已在「下载」取消本次下载。")
            raise ValueError("下载已暂停或等待恢复，可在「下载」继续。")
        # Cancellation only detaches this consumer: the Download Center owns
        # pause/cancel and a subsequent click reattaches to the same task.
        await asyncio.sleep(poll_interval)
