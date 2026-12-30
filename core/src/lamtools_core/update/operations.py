"""Operation catalog for the ``update.*`` RPCs (GUI / CLI shared entry points).

``update.check`` reads the manifest; ``update.download`` and ``update.install``
are the in-app path that replaced "open a browser and run the installer
yourself". Both are host-authoritative: downloads use a short-lived offer stored by the host,
never URLs or digests supplied by the caller, and only a file this process
verified can be run.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from secrets import token_urlsafe
from time import monotonic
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
    missing_update_bytes,
    run_installer,
    start_download,
)


def build_update_operation_catalog(*, transfers=None) -> OperationCatalog:
    """Build an OperationCatalog exposing ``update.check/download/install``.

    ``update.check`` mirrors :func:`lamtools_core.update.checker.check_update`:
    ``status`` is one of ``update_available`` / ``up_to_date`` / ``check_failed``.
    A downloadable result carries a host-owned offer ID for the download RPC.
    The status/install operations keep the existing verified-artifact contract.
    """

    from lamtools_core.update.managed_download import ManagedUpdate

    catalog = OperationCatalog()
    managed = ManagedUpdate(transfers) if transfers is not None else None
    offers: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
    offer_lifetime = 15 * 60

    async def update_check(request: OperationRequest) -> OperationResult:
        del request  # no payload expected
        # The sync HTTP check can block for up to ~10s on a slow network —
        # never let it stall the event loop (audit 11).
        payload: dict[str, Any] = await asyncio.to_thread(check_update)
        size = payload.get("size")
        if payload.get("status") == "update_available" and type(size) is int and size > 0:
            missing = await asyncio.to_thread(
                missing_update_bytes, str(payload.get("file_name") or ""),
                str(payload.get("latest_version") or ""), size, str(payload.get("sha256") or ""),
            )
            payload = {**payload, "missing_bytes": missing}
        if payload.get("status") == "update_available" and payload.get("sha256"):
            now = monotonic()
            while offers and next(iter(offers.values()))[0] <= now:
                offers.popitem(last=False)
            offer_id = token_urlsafe(24)
            offers[offer_id] = now + offer_lifetime, dict(payload)
            if len(offers) > 32:
                offers.popitem(last=False)
            payload = {**payload, "offer_id": offer_id}
        return OperationResult(name="update.check", payload=payload)

    async def update_download(request: OperationRequest) -> OperationResult:
        # user:“更新时可以后台下载。再次点更新键后的卡片继承进度”+(已经有一条下载在跑：
        # 直接把它的进度交回去，不再重新读一遍清单——那一步要走网络，慢的时候会把“继承
        # 进度”变成一次新的等待，清单暂时取不到时还会把正在跑的下载报成失败。)
        try:
            running = await managed.status() if managed else None
        except (ValueError, RuntimeError, OSError, TimeoutError):
            return OperationResult(name="update.download", payload={"ok": False, "error": "暂时无法读取下载任务，请稍后重试。"})
        if running is None:
            running = await asyncio.to_thread(progress_snapshot)
        if running.get("state") == "downloading":
            return OperationResult(
                name="update.download",
                payload={"ok": True, **running, "message": _download_message(running)},
            )
        offer_id = request.payload.get("offer_id")
        offer = offers.get(offer_id) if isinstance(offer_id, str) and len(offer_id) <= 64 else None
        if not offer or offer[0] <= monotonic():
            return OperationResult(
                name="update.download",
                payload={"ok": False, "reason": "offer_expired"},
            )
        checked = offer[1]
        digest = str(checked["sha256"])
        # Returns immediately: a 90 MB download must not hold the request open.
        # The caller polls update.status for progress.
        # user:“用户说无法自动更新”+(公开安装包地址优先，避免匿名资产 API 返回元数据；保留 API 作为备用。)
        download_url = str(checked.get("download_url") or "")
        api_url = str(checked.get("api_download_url") or "")
        size = checked.get("size")
        options = {"expected_size": size} if isinstance(size, int) and not isinstance(size, bool) and size else {}
        version = str(checked.get("latest_version") or "")
        if version and options:
            options["target_version"] = version
        try:
            snapshot = await managed.begin(checked) if managed else None
            if snapshot is None:
                snapshot = await asyncio.to_thread(
                    start_download, download_url or api_url, digest,
                    str(checked.get("file_name") or ""), api_url if download_url else "", **options,
                )
        except (UpdateInstallError, ValueError) as exc:
            return OperationResult(name="update.download", payload={"ok": False, "error": str(exc)})
        except TimeoutError:
            return OperationResult(name="update.download", payload={"ok": False, "error": "下载队列响应超时，请重试。"})
        except OSError:
            return OperationResult(name="update.download", payload={"ok": False, "error": "无法访问更新缓存或下载队列，请检查磁盘状态后重试。"})
        except RuntimeError:
            return OperationResult(name="update.download", payload={"ok": False, "error": "下载服务暂不可用，请重试。"})
        return OperationResult(
            name="update.download",
            payload={
                "ok": True,
                **snapshot,
                "version": str(snapshot.get("version") or checked.get("latest_version") or ""),
                "message": _download_message(snapshot),
            },
        )

    async def update_status(request: OperationRequest) -> OperationResult:
        del request
        try:
            snapshot = await managed.status() if managed else None
        except (ValueError, RuntimeError, OSError, TimeoutError):
            return OperationResult(name="update.status", payload={"ok": False, "error": "暂时无法读取下载任务，请稍后重试。"})
        if snapshot is None:
            snapshot = progress_snapshot()
        return OperationResult(
            name="update.status",
            payload={"ok": True, **snapshot, "message": _download_message(snapshot)},
        )

    async def update_cancel(request: OperationRequest) -> OperationResult:
        # Cancelling is a normal end to a download, not an error: the card asks,
        # the worker stops between chunks, and the state becomes 'cancelled'.
        del request
        try:
            snapshot = await managed.cancel() if managed else None
        except (ValueError, RuntimeError, OSError, TimeoutError):
            return OperationResult(name="update.cancel", payload={"ok": False, "error": "暂时无法取消下载，请稍后重试。"})
        if snapshot is None:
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
            result = await managed.install() if managed else await asyncio.to_thread(run_installer)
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
        if (snapshot.get("transfer") or {}).get("status") == "waiting":
            return "已加入下载队列"
        if snapshot.get("phase") == "verify":
            return f"正在校验安装包{suffix}"
        if total > 0:
            percent = min(100, int(received * 100 / total))
            return f"正在下载 {percent}%（{megabytes:.1f} MB / {total / (1024 * 1024):.1f} MB）{suffix}"
        return f"正在下载（{megabytes:.1f} MB）{suffix}"
    if state == "verified":
        return f"已下载并校验 {snapshot.get('name') or '安装包'}"
    if state == "cancelled":
        if (snapshot.get("transfer") or {}).get("status") in ("paused", "recoverable"):
            return "已暂停下载，可在下载中心继续"
        return "已取消下载"
    if state == "failed":
        return ""
    return ""


__all__ = ["build_update_operation_catalog"]
