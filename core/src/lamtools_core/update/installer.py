"""Download a verified update artifact and hand it to the platform's installer.

Host-side twice over: the artifact is only published (renamed out of its
``.part`` name) after its bytes match the digest the manifest carries, and only a
file this process verified can be run. The UI supplies neither a URL nor a path,
so it cannot point the installer at something the release did not publish.

Installing stays a user decision — the caller sees the message from
:func:`run_installer` and the platform's own installer takes over from there.
On Windows that hand-off ends this process: the returned ``quit`` flag tells the
desktop host to exit, so the old app is gone while the installer replaces its
files.
"""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from lamtools_core.config.network import httpx_client_kwargs
from lamtools_core.distribution import DEFAULT_CONNECTIONS
from lamtools_core.local_models.download_budget import retained_bytes

_log = logging.getLogger(__name__)

#: The Windows installer is ~95 MB; this is a sanity bound against a wrong URL,
#: not a budget anyone should reach.
MAX_ARTIFACT_BYTES = 512 * 1024 * 1024
# A release can explicitly declare a larger installer (e.g. bundled Office).
# An unknown size keeps the less permissive legacy bound.
MAX_DECLARED_ARTIFACT_BYTES = 768 * 1024 * 1024
CHUNK_BYTES = 1 << 20
#: Generous overall budget: a slow but healthy download must not be aborted.
# user:“用户说无法自动更新”+(30 秒无网络响应就尝试备用路径，持续传输的大文件可以下载更久。)
DOWNLOAD_IDLE_TIMEOUT_SECONDS = 30.0

#: How the in-app install runs the installer: no questions (progress still shows),
#: no reboot prompt, and the app is started again once the files are in place —
#: an update that ends with the user staring at a closed window is not finished.
#: The log lands next to the verified download so a failed install leaves
#: something to read (the app itself is gone by then).
INSTALLER_ARGUMENTS = ("/SILENT", "/NORESTART", "/AUTORESTART=1")

#: How the installer is started on Windows. It must outlive this process: the
#: desktop shell runs the backend inside a job object that kills every member
#: when the app exits (``create_backend_job``), and the app exits as part of this
#: hand-off. ``CREATE_BREAKAWAY_FROM_JOB`` leaves that job — allowed because the
#: shell sets ``JOB_OBJECT_LIMIT_BREAKAWAY_OK`` — while the other two flags
#: detach the installer from this process's console and process group.
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
INSTALLER_SPAWN_FLAGS = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB

#: Serializes download claims and installer handoff within a Core process.
_DOWNLOAD_GATE = threading.Lock()

#: One confirmed Windows installer at a time. While Sunday is still running,
#: retries reuse the original process instead of launching another setup.
_INSTALL_HANDOFF_LOCK = threading.Lock()
_INSTALL_HANDOFF: tuple[str, str, subprocess.Popen] | None = None

#: Live download state, so the UI can show progress instead of a blind spinner.
_PROGRESS_LOCK = threading.Lock()
_PROGRESS: dict[str, Any] = {
    "state": "idle",  # idle | downloading | verified | failed
    "received": 0,
    "total": 0,
    "name": "",
    "sha256": "",
    "version": "",
    "path": "",
    "error": "",
    # 这条下载实际走的出口：accelerator | proxy | configured | direct。
    "route": "",
    "phase": "",
}


class UpdateInstallError(RuntimeError):
    """A download or install step that cannot proceed."""


class UpdateCancelled(UpdateInstallError):
    """The running download was cancelled by the caller (not a failure)."""


#: Set while a cancel is pending; the download worker checks it between chunks.
_CANCEL = threading.Event()


def download_dir() -> Path:
    override = os.environ.get("LAMTOOLS_UPDATE_DIR", "").strip()
    root = Path(override) if override else Path(tempfile.gettempdir()) / "sunday-update"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _safe_name(value: str) -> str:
    name = Path(str(value or "")).name.strip()
    if not name or len(name) > 120 or not all(character.isalnum() or character in "._-" for character in name):
        raise UpdateInstallError("安装包文件名无效")
    return name


def progress_snapshot() -> dict[str, Any]:
    """The current download state, safe to read from another thread or task."""
    with _PROGRESS_LOCK:
        return dict(_PROGRESS)


def _set_progress(**fields: Any) -> None:
    with _PROGRESS_LOCK:
        _PROGRESS.update(fields)


def _artifact_budget(expected_size: int) -> int:
    if expected_size < 0 or expected_size > MAX_DECLARED_ARTIFACT_BYTES:
        raise UpdateInstallError("发布清单中的安装包大小超出允许范围")
    return expected_size or MAX_ARTIFACT_BYTES


def start_download(
    url: str, sha256: str, file_name: str = "", fallback_url: str = "", *,
    expected_size: int = 0, target_version: str = "", keep_partial_on_cancel: bool = False,
) -> dict[str, Any]:
    """Begin a download in a worker thread and return at once.

    Long downloads must not hold the UI's request open: the caller polls
    :func:`progress_snapshot` instead. A second call while one is running is a
    no-op, so a reopened panel resumes watching the same download.
    """
    expected = str(sha256 or "").strip().lower()
    _artifact_budget(expected_size)
    name = _safe_name(file_name or url.rsplit("/", 1)[-1])
    with _DOWNLOAD_GATE:
        current = progress_snapshot()
        if current["state"] == "downloading":
            if (current["sha256"], current.get("version", ""), current.get("name", "")) != (
                expected, target_version, name,
            ):
                raise UpdateInstallError("另一个版本正在下载，请等它结束或先取消")
            return current
        _CANCEL.clear()
        _set_progress(
            state="downloading", received=0, total=expected_size, name=name, sha256=expected,
            version=target_version,
            path="", error="", route="", phase="prepare",
        )
        options = {"expected_size": expected_size} if expected_size else {}
        if target_version:
            options["target_version"] = target_version
        if keep_partial_on_cancel:
            options["keep_partial_on_cancel"] = True
        worker = threading.Thread(
            target=_download_worker, args=(url, expected, file_name, fallback_url),
            kwargs=options,
            daemon=True, name="sunday-update-download",
        )
        try:
            worker.start()
        except RuntimeError as exc:
            _set_progress(state="failed", error="无法启动下载")
            raise UpdateInstallError("无法启动下载") from exc
        return progress_snapshot()


def cancel_download(*, identity: tuple[str, str, str] | None = None) -> dict[str, Any]:
    """Ask the running download to stop and report the state right away.

    The worker checks the flag between chunks, so the transfer stops within one
    chunk (1 MB) and then removes the partial file through its own cleanup; the
    state it leaves behind is ``cancelled``, never ``failed``. Cancelling when
    nothing runs is a no-op rather than an error — the card can be clicked twice.
    """
    with _DOWNLOAD_GATE:
        current = progress_snapshot()
        if current["state"] == "downloading" and (identity is None or download_identity(current) == identity):
            _CANCEL.set()
        return current


def _download_worker(
    url: str, sha256: str, file_name: str, fallback_url: str = "", *,
    expected_size: int = 0, target_version: str = "", keep_partial_on_cancel: bool = False,
) -> None:
    try:
        options = {"expected_size": expected_size} if expected_size else {}
        if target_version:
            options["target_version"] = target_version
        if keep_partial_on_cancel:
            options["keep_partial_on_cancel"] = True
        result = download_update(url, sha256, file_name, fallback_url, **options)
    except UpdateCancelled:
        _set_progress(state="cancelled", error="")
    except UpdateInstallError as exc:
        _set_progress(state="failed", error=str(exc))
    except Exception as exc:  # noqa: BLE001 — the worker must never take the process down
        _set_progress(state="failed", error=f"下载安装包失败：{exc}")
    else:
        _set_progress(
            state="verified",
            phase="",
            received=result["bytes"],
            total=result["bytes"],
            name=result["name"],
            sha256=result["sha256"],
            path=result["path"],
            error="",
        )


@contextmanager
def _exclusive_partial(path: Path):
    """One Windows Core owns this target even with multiple portable copies."""
    import msvcrt

    lock = path.with_suffix(path.suffix + ".lock")
    if lock.is_symlink():
        raise UpdateInstallError("更新缓存目录不可用")
    with lock.open("a+b") as handle:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise UpdateInstallError("另一个 Sunday 正在下载同一安装包，请稍后重试") from exc
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def _allow_resume(name, version, size):
    return (sys.platform == "win32" and size > 0 and isinstance(version, str)
            and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?", version)
            and name == f"Sunday_{version}_x64-setup.exe")


def download_identity(state: dict[str, Any]) -> tuple[str, str, str]:
    return state.get("sha256", ""), state.get("version", ""), state.get("name", "")


def managed_update_path(name: str, version: str, size: int, digest: str) -> Path | None:
    if not _allow_resume(name, version, size) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        return None
    _artifact_budget(size)
    return download_dir().absolute() / digest / name


def restore_verified_download(target: Path, version: str, size: int, expected: str) -> dict[str, Any]:
    """Rebuild the ordinary installer receipt from the pinned local file, never fetch or install."""
    with _DOWNLOAD_GATE:
        current = progress_snapshot()
        if current["state"] == "downloading":
            raise UpdateInstallError("另一个版本正在下载，请等它结束或先取消")
        if current["state"] == "verified" and download_identity(current) == (expected, version, target.name):
            return current
        _verify_current_download(target, expected)
        if target.stat().st_size != size:
            raise UpdateInstallError("安装包大小与发布清单不一致")
        _set_progress(state="verified", name=target.name, received=size, total=size, sha256=expected,
                      version=version, path=str(target), phase="", error="", route="")
        return progress_snapshot()


def missing_update_bytes(name: str, version: str, size: int, digest: str) -> int:
    """Only the manifest-bound Windows cache is eligible for reuse here."""
    if not _allow_resume(name, version, size) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        return size
    override = os.environ.get("LAMTOOLS_UPDATE_DIR", "").strip()
    root = Path(override) if override else Path(tempfile.gettempdir()) / "sunday-update"
    target = root / digest / name
    if retained_bytes(target, digest, size) == size:
        return 0
    partial = target.with_name(f".{name}.{size}.part")
    return size - retained_bytes(partial, digest, size)


def _track_bytes(count, total):
    _set_progress(received=count, total=total, phase="verify" if total and count == total else "download")


def _download_resumable_update(url, target, expected, size, fallback_url, *, keep_partial_on_cancel=False):
    import httpx
    from lamtools_core.distribution import download_file

    partial = target.with_name(f".{target.name}.{size}.part")
    if partial.is_symlink() or target.is_symlink() or any(
            x.is_symlink() or x.is_junction() for x in (target.parent, target.parent.parent)):
        raise UpdateInstallError("更新缓存目录不可用")

    def check_cancelled():
        if _CANCEL.is_set():
            raise UpdateCancelled("下载已取消")
    with _exclusive_partial(partial):
        try:
            check_cancelled()
            if target.is_file() and target.stat().st_size == size:
                try:
                    _set_progress(phase="verify")
                    _verify_current_download(target, expected)
                except UpdateInstallError:
                    pass
                else:
                    check_cancelled()
                    return {"path": str(target), "name": target.name, "bytes": size, "sha256": expected}
            partial.touch(exist_ok=True)
            if not partial.is_file():
                raise UpdateInstallError("更新缓存目录不可用")
            download_file(url, partial, expected_sha256=expected, max_bytes=size, resume_size=size,
                          timeout=DOWNLOAD_IDLE_TIMEOUT_SECONDS,
                          headers={"User-Agent": _user_agent(), "Accept": "application/octet-stream"},
                          progress=_track_bytes,
                          cancel=check_cancelled, fallback_urls=(fallback_url,) if fallback_url else (),
                          on_route=lambda kind: _set_progress(route=kind))
            check_cancelled()
            os.replace(partial, target)
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            if partial.is_file() and 0 < partial.stat().st_size < size:
                raise UpdateInstallError("下载连接中断，已保留进度。再次下载可继续。") from exc
            partial.unlink(missing_ok=True)
            raise UpdateInstallError("下载连接中断，请重试。") from exc
        except UpdateCancelled:
            if not keep_partial_on_cancel:
                partial.unlink(missing_ok=True)
            raise
        except Exception as exc:
            partial.unlink(missing_ok=True)
            if isinstance(exc, UpdateInstallError):
                raise
            if "sha256 mismatch" in str(exc):
                raise UpdateInstallError("安装包摘要不一致，已删除，请重新下载。") from exc
            raise UpdateInstallError("下载未通过校验，请重新下载。") from exc
    return {"path": str(target), "name": target.name, "bytes": size, "sha256": expected}


def download_update(
    url: str, sha256: str, file_name: str = "", fallback_url: str = "", *,
    expected_size: int = 0, target_version: str = "", keep_partial_on_cancel: bool = False,
) -> dict[str, Any]:
    """Stream ``url`` into the update directory, verifying ``sha256``.

    Returns ``{"path", "name", "bytes", "sha256"}`` for the verified file. A
    digest mismatch removes the partial download and raises.
    """
    budget = _artifact_budget(expected_size)
    expected = str(sha256 or "").strip().lower()
    if len(expected) != 64 or any(character not in "0123456789abcdef" for character in expected):
        raise UpdateInstallError("发布清单没有提供可用的 sha256，无法校验安装包")
    parsed = urlparse(url)
    loopback = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme != "https" and not (parsed.scheme == "http" and loopback):
        # The same rule the mobile host applies: https everywhere except the
        # loopback servers the tests use, where there is no network to protect.
        raise UpdateInstallError("安装包必须通过 https 下载")
    name = _safe_name(file_name or url.rsplit("/", 1)[-1])
    # Distinct release contents cannot replace one another, even across processes.
    directory = download_dir() / expected
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / name
    if _allow_resume(name, target_version, expected_size):
        return _download_resumable_update(url, target, expected, expected_size, fallback_url,
                                          keep_partial_on_cancel=keep_partial_on_cancel)
    handle, partial_name = tempfile.mkstemp(prefix=target.name + ".", suffix=".part", dir=target.parent)
    os.close(handle)
    partial = Path(partial_name)
    received = 0
    try:
        # user:“整个商店的应用更新还是插件更新…自动通过网络拓展加速”+(统一从零重试，保留进度、取消与摘要校验)。
        from lamtools_core.distribution import download_file
        def check_cancelled():
            if _CANCEL.is_set():
                raise UpdateCancelled("下载已取消")
        # user:“sunday更新 可以优先 easy net 吗？这样更新的速度会快一些”+(安装包走本机加速/代理，并拆成多段并发取，摘要仍对整包校验)。
        result = download_file(url, partial, expected_sha256=expected, max_bytes=budget,
                               timeout=DOWNLOAD_IDLE_TIMEOUT_SECONDS,
                               headers={"User-Agent": _user_agent(), "Accept": "application/octet-stream"},
                               progress=_track_bytes,
                               cancel=check_cancelled, fallback_urls=(fallback_url,) if fallback_url else (),
                               connections=DEFAULT_CONNECTIONS,
                               on_route=lambda kind: _set_progress(route=kind))
        received = result["bytes"]
        if expected_size and received != expected_size:
            raise UpdateInstallError("安装包大小与发布清单不一致，未保留下载")
        check_cancelled()
        os.replace(partial, target)
    except UpdateInstallError:
        raise
    except ValueError as exc:
        # A digest mismatch is the one transport failure whose English text must
        # not reach the user: the download is thrown away and said in one line.
        if "sha256 mismatch" in str(exc):
            raise UpdateInstallError("安装包摘要不一致，已删除下载，请重试") from exc
        raise UpdateInstallError(f"下载安装包失败：{exc}") from exc
    except Exception as exc:  # noqa: BLE001 — every transport failure is one user-facing reason
        raise UpdateInstallError(f"下载安装包失败：{exc}") from exc
    finally:
        partial.unlink(missing_ok=True)
    _log.info("Update: downloaded %s (%s bytes, sha256 verified, route=%s)", name, received, progress_snapshot().get("route") or "direct")
    return {"path": str(target), "name": name, "bytes": received, "sha256": expected}


def run_installer(path: str = "", *, expected_identity: tuple[str, str, str] | None = None) -> dict[str, Any]:
    """Run the installer this process verified, or reveal it where that is unsupported.

    ``quit`` in the result is the caller's instruction: on Windows the installer
    is already running on its own and the app must exit for it to replace files,
    while on the other platforms nothing was started and the app stays up.
    """
    with _DOWNLOAD_GATE:
        download = progress_snapshot()
        verified_path = str(download.get("path") or "")
        verified_hash = str(download.get("sha256") or "")
        if download.get("state") != "verified" or not verified_path or not verified_hash:
            raise UpdateInstallError("只能运行当前下载并校验通过的安装包")
        if expected_identity is not None and download_identity(download) != expected_identity:
            raise UpdateInstallError("当前校验通过的安装包与选中的更新版本不一致，请重新下载。")
        candidate = Path(verified_path)
        if path and Path(path).resolve() != candidate.resolve():
            raise UpdateInstallError("请求的安装包不是当前校验通过的下载")
        if sys.platform != "win32":
            _verify_current_download(candidate, verified_hash)
            _reveal(candidate.parent)
            return {
                "path": str(candidate),
                "quit": False,
                "message": "已打开安装包所在文件夹；自动安装目前仅支持 Windows。",
            }
        global _INSTALL_HANDOFF
        with _INSTALL_HANDOFF_LOCK:
            identity = (str(candidate), verified_hash)
            active = _INSTALL_HANDOFF
            if active is not None and active[2].poll() is None:
                if active[:2] != identity:
                    raise UpdateInstallError("另一个更新安装程序正在运行，请先等它退出再重试。")
            else:
                _INSTALL_HANDOFF = None
                _verify_current_download(candidate, verified_hash)
                process = _launch_installer(candidate)
                _INSTALL_HANDOFF = (*identity, process)
                _log.info("Update: started installer %s", candidate.name)
        return {
            "path": str(candidate),
            "quit": True,
            "message": "正在安装；Sunday 即将退出，装好后会自动打开。",
        }


def _verify_current_download(candidate: Path, expected: str) -> None:
    try:
        with candidate.open("rb") as stream:
            before = os.fstat(stream.fileno())
            digest = hashlib.sha256()
            while chunk := stream.read(CHUNK_BYTES):
                digest.update(chunk)
        after = candidate.stat()
    except OSError as exc:
        raise UpdateInstallError("安装包无法读取，请重新下载") from exc
    if (
        digest.hexdigest() != expected
        or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
        != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
    ):
        raise UpdateInstallError("安装包在下载后发生变化，请重新下载")


def installer_arguments(log_path: Path | None = None, fail_report_path: Path | None = None) -> list[str]:
    """The switches the in-app install hands the setup.

    ``/LOG`` goes next to the verified download: the app is gone while the
    installer works, so that file is the only record a failed install leaves.
    ``/FAILREPORT`` is where the setup writes why it refused to install - the
    process names, PIDs and files that are still in the way - so the reason
    survives the setup window instead of vanishing with it.
    """
    arguments = list(INSTALLER_ARGUMENTS)
    if log_path is not None:
        arguments.append(f"/LOG={log_path}")
    if fail_report_path is not None:
        arguments.append(f"/FAILREPORT={fail_report_path}")
    return arguments


def _launch_installer(candidate: Path) -> subprocess.Popen:
    """Start the verified installer and confirm it can survive Sunday exiting."""
    log_path = download_dir() / "install-last.log"
    failure_path = download_dir() / "install-failure.txt"
    # A report from an earlier attempt would be read as this attempt's verdict.
    failure_path.unlink(missing_ok=True)
    arguments = installer_arguments(log_path, failure_path)
    # user:“不确定，这里你检修了吗？”+(实测 Windows 拒绝脱离作业时，os.startfile 启动的安装器会随应用退出；只有拿到进程并验证后才交接。)
    flags = INSTALLER_SPAWN_FLAGS
    if _process_is_in_a_job(os.getpid()) is False:
        flags &= ~CREATE_BREAKAWAY_FROM_JOB
    try:
        process = subprocess.Popen(  # noqa: S603 — the digest was verified before publishing the file
            [str(candidate), *arguments],
            cwd=str(candidate.parent),
            creationflags=flags,
            close_fds=True,
        )
    except OSError as exc:
        raise UpdateInstallError(
            f"无法启动独立的安装程序，Sunday 将保持运行（{exc}）。安装包：{candidate}"
        ) from exc

    # user:“有用户提到「更新器那个 Popen.close()的bug」，查一下是否存在，修掉”+
    # (确实存在：subprocess.Popen 没有 close() 方法，原来那句只要执行到就是
    #  AttributeError。它偏偏在「安装程序启动后立即退出（退出码 N）」这条路径上执行，
    #  于是真正的失败原因被一句属性错误顶掉：设置页只看到莫名其妙的报错，重试也永远
    #  读不到退出码。)
    #
    # 安装程序没有接任何管道（stdout/stderr 都是 None），没有可关的句柄；已退出的子
    # 进程已由 poll() 收走；仍在运行的那个必须活过本进程——这正是下面的检查要证明的
    # 事。所以这里不做任何「关闭」动作。
    _confirm_installer_survives(process, candidate, arguments, log_path, failure_path)
    return process


#: How long a freshly started setup has to prove it is alive and outside our job.
LAUNCH_CONFIRM_SECONDS = 1.5

_SYNCHRONIZE = 0x00100000
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _process_is_in_a_job(process_id: int) -> bool | None:
    """Whether ``process_id`` belongs to any job object, or None when unknown.

    The desktop shell runs the backend inside a kill-on-close job, so a setup
    that is still a member of a job dies when the app exits. ``IsProcessInJob``
    called with a NULL job handle answers exactly that question.
    """
    if sys.platform != "win32" or process_id <= 0:
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.IsProcessInJob.restype = wintypes.BOOL
    kernel32.IsProcessInJob.argtypes = (wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL))
    handle = kernel32.OpenProcess(_SYNCHRONIZE | _PROCESS_QUERY_LIMITED_INFORMATION, False, process_id)
    if not handle:
        return None
    try:
        result = wintypes.BOOL()
        if not kernel32.IsProcessInJob(handle, None, ctypes.byref(result)):
            return None
        return bool(result)
    finally:
        kernel32.CloseHandle(handle)


def _confirm_installer_survives(
    process: subprocess.Popen,
    candidate: Path,
    arguments: list[str],
    log_path: Path,
    failure_path: Path,
) -> None:
    """Fail the hand-off instead of quitting for an installer that is already gone.

    Two failure modes matter and both are decided within a couple of seconds: the
    setup exits at once (a broken artifact, a blocked executable, a refused
    command line), or it is still inside the job object that kills everything
    when the app exits. In either case the app must stay up and say so, because
    quitting leaves the user with no app and no update.
    """
    deadline = time.monotonic() + LAUNCH_CONFIRM_SECONDS
    while True:
        exit_code = process.poll()
        if exit_code is not None:
            raise UpdateInstallError(
                f"安装程序启动后立即退出（退出码 {exit_code}），本次更新没有开始。安装日志：{log_path}"
            )
        membership = _process_is_in_a_job(process.pid)
        if membership is True or time.monotonic() >= deadline:
            break
        time.sleep(0.1)
    if membership is not False:
        try:
            process.terminate()
            process.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired) as exc:
            _log.warning("Update: could not stop unconfirmed setup %s: %s", process.pid, exc)
        raise UpdateInstallError(
            f"无法确认安装程序能在 Sunday 退出后继续运行，Sunday 将保持运行。安装包：{candidate}"
        )
    _record_launch(candidate, arguments, log_path, failure_path, process_id=process.pid, mode="detached")


def _record_launch(
    candidate: Path,
    arguments: list[str],
    log_path: Path,
    failure_path: Path,
    *,
    process_id: int,
    mode: str,
) -> None:
    """Leave a record of what was started, with which switches and when.

    The app is gone while the setup works, so this file plus the setup log is all
    support has when an update fails on a machine that cannot be reproduced.
    """
    record = {
        "installer": str(candidate),
        "arguments": arguments,
        "process_id": process_id,
        "mode": mode,
        "log": str(log_path),
        "failure_report": str(failure_path),
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    try:
        (download_dir() / "install-launch.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError as exc:
        _log.warning("Update: could not write the launch record: %s", exc)
    _log.info("Update: installer started (pid=%s, mode=%s, log=%s)", process_id or "-", mode, log_path)


def _reveal(directory: Path) -> None:
    for command in (["xdg-open", str(directory)], ["open", str(directory)]):
        try:
            subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            continue


def _user_agent() -> str:
    from lamtools_core import __version__

    return f"Sunday/{__version__} (update-download)"


__all__ = [
    "MAX_ARTIFACT_BYTES",
    "UpdateCancelled",
    "UpdateInstallError",
    "cancel_download",
    "download_dir",
    "download_update",
    "installer_arguments",
    "progress_snapshot",
    "run_installer",
    "start_download",
]
