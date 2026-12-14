"""Operation catalog for the ``update.*`` RPCs (GUI / CLI shared entry points).

``update.check`` reads the manifest; ``update.download`` and ``update.install``
are the in-app path that replaced "open a browser and run the installer
yourself". Both are host-authoritative: the download re-reads the manifest for
its URL and digest rather than trusting the caller, and only a file this process
verified can be run.
"""

from __future__ import annotations

import asyncio
from typing import Any

from lamtools_core.app.operation_catalog import (
    OperationCatalog,
    OperationRequest,
    OperationResult,
)
from lamtools_core.update.checker import check_update, is_prerelease_build, prerelease_update_allowed
from lamtools_core.update.installer import (
    UpdateInstallError,
    cancel_download,
    progress_snapshot,
    run_installer,
    start_download,
)


def build_update_operation_catalog() -> OperationCatalog:
    """Build an OperationCatalog exposing ``update.check/download/install``.

    ``update.check`` mirrors :func:`lamtools_core.update.checker.check_update`:
    ``status`` is one of ``update_available`` / ``up_to_date`` / ``check_failed``.
    The other two answer ``{"ok": bool, ...}`` and never raise.
    """

    catalog = OperationCatalog()

    async def update_check(request: OperationRequest) -> OperationResult:
        del request  # no payload expected
        # The sync HTTP check can block for up to ~10s on a slow network —
        # never let it stall the event loop (audit 11).
        payload: dict[str, Any] = await asyncio.to_thread(check_update)
        return OperationResult(name="update.check", payload=payload)

    async def update_download(request: OperationRequest) -> OperationResult:
        del request  # no payload: the host decides what may be downloaded
        # user:“更新时可以后台下载。再次点更新键后的卡片继承进度”+(已经有一条下载在跑：
        # 直接把它的进度交回去，不再重新读一遍清单——那一步要走网络，慢的时候会把“继承
        # 进度”变成一次新的等待，清单暂时取不到时还会把正在跑的下载报成失败。)
        running = await asyncio.to_thread(progress_snapshot)
        if running.get("state") == "downloading":
            return OperationResult(
                name="update.download",
                payload={"ok": True, **running, "message": _download_message(running)},
            )
        checked: dict[str, Any] = await asyncio.to_thread(check_update)
        if checked.get("status") != "update_available":
            return OperationResult(
                name="update.download",
                payload={"ok": False, "error": "当前没有可安装的更新，请先检查更新"},
            )
        digest = str(checked.get("sha256") or "")
        if not digest:
            return OperationResult(
                name="update.download",
                payload={"ok": False, "error": "发布清单没有提供 sha256，无法校验安装包"},
            )
        # Returns immediately: a 90 MB download must not hold the request open.
        # The caller polls update.status for progress.
        # (公开安装包地址优先，避免匿名资产 API 返回元数据；保留 API 作为备用。)
        download_url = str(checked.get("download_url") or "")
        api_url = str(checked.get("api_download_url") or "")
        size = checked.get("size")
        options = {"expected_size": size} if isinstance(size, int) and not isinstance(size, bool) and size else {}
        try:
            snapshot = await asyncio.to_thread(
                start_download, download_url or api_url, digest,
                str(checked.get("file_name") or ""), api_url if download_url else "", **options,
            )
        except UpdateInstallError as exc:
            return OperationResult(name="update.download", payload={"ok": False, "error": str(exc)})
        return OperationResult(
            name="update.download",
            payload={
                "ok": True,
                **snapshot,
                "version": str(checked.get("latest_version") or ""),
                "message": _download_message(snapshot),
            },
        )

    async def update_status(request: OperationRequest) -> OperationResult:
        del request
        snapshot = progress_snapshot()
        return OperationResult(
            name="update.status",
            payload={"ok": True, **snapshot, "message": _download_message(snapshot)},
        )

    async def update_cancel(request: OperationRequest) -> OperationResult:
        # Cancelling is a normal end to a download, not an error: the card asks,
        # the worker stops between chunks, and the state becomes 'cancelled'.
        del request
        snapshot = await asyncio.to_thread(cancel_download)
        return OperationResult(
            name="update.cancel",
            payload={"ok": True, **snapshot, "message": _download_message(snapshot)},
        )

    async def update_install(request: OperationRequest) -> OperationResult:
        del request  # no payload: the verified file is host-held state
        if is_prerelease_build() and not prerelease_update_allowed():
            # user:“加”+(内部测试版只走 update-constant.ps1；应用内安装会把后端换成
            # 另一套布局/字段，实测能直接让 constant 起不来。)
            return OperationResult(
                name="update.install",
                payload={
                    "ok": False,
                    "error": "内部测试版不通过应用内更新安装，请用 update-constant.ps1 更新",
                },
            )
        try:
            result = await asyncio.to_thread(run_installer)
        except UpdateInstallError as exc:
            return OperationResult(name="update.install", payload={"ok": False, "error": str(exc)})
        return OperationResult(name="update.install", payload={"ok": True, **result})

    catalog.register("update.check", update_check)
    catalog.register("update.download", update_download)
    catalog.register("update.status", update_status)
    catalog.register("update.cancel", update_cancel)
    catalog.register("update.install", update_install)
    return catalog


#: 出口名：只在真的走了 EasyNet 时说，直连不必解释。
_ROUTE_LABELS = {"accelerator": "本机加速", "proxy": "EasyNet 代理"}


def _download_message(snapshot: dict[str, Any]) -> str:
    """One line the UI can show verbatim, in the same shape both hosts use."""
    state = str(snapshot.get("state") or "idle")
    route = _ROUTE_LABELS.get(str(snapshot.get("route") or ""))
    suffix = f" · 走{route}" if route else ""
    received = int(snapshot.get("received") or 0)
    total = int(snapshot.get("total") or 0)
    megabytes = received / (1024 * 1024)
    if state == "downloading":
        if total > 0:
            percent = min(100, int(received * 100 / total))
            return f"正在下载 {percent}%（{megabytes:.1f} MB / {total / (1024 * 1024):.1f} MB）{suffix}"
        return f"正在下载（{megabytes:.1f} MB）{suffix}"
    if state == "verified":
        return f"已下载并校验 {snapshot.get('name') or '安装包'}"
    if state == "cancelled":
        return "已取消下载"
    if state == "failed":
        return ""
    return ""


__all__ = ["build_update_operation_catalog"]
