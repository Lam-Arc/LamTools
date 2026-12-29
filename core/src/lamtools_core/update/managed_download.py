"""One Download Center row around the existing release-pinned installer writer."""
from __future__ import annotations

import asyncio
from pathlib import Path

from .checker import check_update
from .installer import (
    UpdateInstallError, cancel_download, download_identity, managed_update_path,
    progress_snapshot, restore_verified_download, run_installer, start_download,
)


def _describe(offer):
    size = offer.get("size")
    if type(size) is not int or size <= 0:
        return None
    version = str(offer.get("latest_version") or "")
    digest = str(offer.get("sha256") or "")
    name = str(offer.get("file_name") or "")
    target = managed_update_path(name, version, size, digest)
    if target is None:
        return None
    return {"source": "update", "kind": "windows-release", "key": version,
            "title": "Sunday " + version, "destination": str(target), "sha256": digest,
            "expected_bytes": size, "max_bytes": size}


def _run(spec, get_authorized_offer):
    target = Path(spec["destination"])
    identity = spec["sha256"], spec["key"], target.name

    async def run(report):
        offer = await get_authorized_offer()
        if _describe(offer) != spec:
            raise UpdateInstallError("原版本已不再由更新清单提供，请重新检查更新。")
        primary = str(offer.get("download_url") or "")
        fallback = str(offer.get("api_download_url") or "")
        starting = asyncio.create_task(asyncio.to_thread(
            start_download, primary or fallback, identity[0], target.name, fallback if primary else "",
            expected_size=spec["expected_bytes"], target_version=identity[1], keep_partial_on_cancel=True,
        ))
        writer = False
        try:
            await asyncio.shield(starting)
            writer = True
            while True:
                current = progress_snapshot()
                if download_identity(current) != identity:
                    raise UpdateInstallError("更新任务已改变，请重新检查更新。")
                report(int(current["received"]))
                if current["state"] == "verified" and Path(current["path"]) == target:
                    return target
                if current["state"] != "downloading":
                    raise UpdateInstallError(current.get("error") or "更新下载已停止。")
                await asyncio.sleep(.15)
        except asyncio.CancelledError:
            # A pause can land while start_download is creating its original
            # writer. Let it exit before the queue starts a new generation.
            result = (await asyncio.gather(starting, return_exceptions=True))[0]
            if writer or not isinstance(result, BaseException):
                await asyncio.to_thread(cancel_download, identity=identity)
                current = progress_snapshot()
                while download_identity(current) == identity and current["state"] == "downloading":
                    await asyncio.sleep(.05)
                    current = progress_snapshot()
            raise
    return run


def resolve_persisted_update(row):
    """Recheck the actual public manifest after an explicit resume, not a saved URL."""
    recipe = row.get("recipe") or {}
    if row.get("source") != "update" or recipe.get("kind") != "windows-release":
        return None
    spec = {"source": "update", "kind": "windows-release", "key": recipe["key"],
            "title": "Sunday " + recipe["key"], "destination": str(Path(row["directory"]) / row["filename"]),
            "sha256": row["sha256"], "expected_bytes": row["expected_bytes"], "max_bytes": row["max_bytes"]}

    async def authorized_offer():
        offer = await asyncio.to_thread(check_update)
        if offer.get("status") != "update_available":
            raise UpdateInstallError("原版本已不再由更新清单提供，请重新检查更新。")
        return offer

    return _run(spec, authorized_offer)


class ManagedUpdate:
    def __init__(self, manager):
        self._manager = manager
        self._current = None
        self._controls = asyncio.Lock()

    def _payload(self, row, spec):
        real = progress_snapshot()
        identity = spec["sha256"], spec["key"], Path(spec["destination"]).name
        snapshot = real if identity == download_identity(real) else {}
        snapshot = {**snapshot, "version": spec["key"], "name": identity[2], "sha256": identity[0]}
        state = row["status"]
        if state in ("waiting", "active"):
            result = {**snapshot, "state": "downloading", "phase": snapshot.get("phase") or "download"}
        elif state == "complete" and snapshot.get("state") == "verified":
            result = snapshot
        elif state in ("paused", "recoverable", "removed"):
            result = {**snapshot, "state": "cancelled", "error": ""}
        else:
            result = {**snapshot, "state": "failed", "error": snapshot.get("error") or row.get("errorText")
                      or "更新文件尚未由本次应用校验，请重新检查更新。"}
        return {**result, "received": int(row.get("completedLength") or 0), "total": spec["expected_bytes"],
                "transfer": {"gid": row["gid"], "filename": row["filename"], "status": state}}

    async def begin(self, offer):
        async with self._controls:
            joined = await self.status()
            if joined and joined["state"] == "downloading":
                return joined
            manager = self._manager()
            spec = _describe(offer) if manager else None
            if spec is None:
                self._current = None
                return None

            async def initial_offer():
                return offer

            row = await manager.enqueue(spec, _run(spec, initial_offer))
            self._current = manager, spec, row["gid"]
            if row["status"] == "complete":
                await asyncio.to_thread(restore_verified_download, Path(spec["destination"]), spec["key"],
                                        spec["expected_bytes"], spec["sha256"])
            return await self.status()

    async def status(self):
        if self._current is None:
            # Once a persisted queue row starts its approved writer, the
            # ordinary About card can reattach without a new offer/download.
            manager = self._manager()
            real = progress_snapshot()
            digest, version, name = download_identity(real)
            spec = _describe({"sha256": digest, "latest_version": version, "file_name": name,
                              "size": real.get("total")}) if manager and digest and version and name else None
            if spec is None:
                return None
            row = await manager.find(spec)
            if row is None:
                return None
            self._current = manager, spec, row["gid"]
            return self._payload(row, spec)
        manager, spec, gid = self._current
        row = await manager.status(gid)
        if row is None:
            # A known selection must not fall back to an unrelated legacy
            # verification receipt when the download controller loses its row.
            return {"state": "failed", "version": spec["key"],
                    "name": Path(spec["destination"]).name, "sha256": spec["sha256"],
                    "received": 0, "total": spec["expected_bytes"], "path": "",
                    "error": "当前更新下载任务已不存在，请重新下载。"}
        return self._payload(row, spec)

    async def install(self):
        # The queue can be downloading (or waiting to start) a different
        # release while the legacy writer still holds a verified older file.
        # Serialize the About card's controls; validate the selected identity
        # again inside the installer's native download gate.
        async with self._controls:
            try:
                snapshot = await self.status()
            except (ValueError, RuntimeError, OSError, TimeoutError) as exc:
                raise UpdateInstallError("暂时无法确认更新任务状态，请稍后重试。") from exc
            if self._current is None:
                return await asyncio.to_thread(run_installer)
            if not snapshot or snapshot.get("state") != "verified":
                raise UpdateInstallError("当前更新尚未完成校验，请继续下载后重试。")
            _, spec, _ = self._current
            identity = spec["sha256"], spec["key"], Path(spec["destination"]).name
            return await asyncio.to_thread(run_installer, expected_identity=identity)

    async def cancel(self):
        async with self._controls:
            await self.status()
            if self._current is None:
                return None
            manager, spec, _gid = self._current
            await manager.cancel(spec)
            return await self.status()
