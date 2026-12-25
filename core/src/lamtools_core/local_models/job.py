"""The app owns this process tree, not whatever else happens to use the same port."""
# (托管模型跟随 Sunday 退出；只停止本次创建的 Job，不按名称或端口杀进程。)
from __future__ import annotations

import ctypes
from ctypes import wintypes as w
from dataclasses import dataclass
import logging
import socket
import struct
from threading import Thread
from typing import Literal

from lamtools_core.runtime.win_job_spawn import spawn_in_job, CREATE_NO_WINDOW


_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class OwnerStatus:
    state: Literal["owned", "foreign", "not_listening", "unknown"]
    reason: str
    winerror: int | None = None


def _listener_pid(port: int) -> int | OwnerStatus:
    # AF_INET / TCP_TABLE_OWNER_PID_LISTENER; a successful empty table is
    # different from Win32 failing to query the table.
    get_table = ctypes.WinDLL("iphlpapi").GetExtendedTcpTable
    get_table.argtypes = [w.LPVOID, ctypes.POINTER(w.DWORD), w.BOOL, w.ULONG, ctypes.c_int, w.ULONG]
    get_table.restype = w.DWORD
    size = w.DWORD(0)
    for _ in range(3):
        buf = ctypes.create_string_buffer(size.value) if size.value else None
        rc = get_table(buf, ctypes.byref(size), False, socket.AF_INET, 3, 0)
        if rc == 122:  # ERROR_INSUFFICIENT_BUFFER
            continue
        if rc:
            return OwnerStatus("unknown", "tcp_table_failed", rc)
        if buf is None or len(buf) < 4:
            return OwnerStatus("unknown", "tcp_table_incomplete")
        n = struct.unpack_from("<I", buf)[0]
        if n > (len(buf) - 4) // 24:
            return OwnerStatus("unknown", "tcp_table_incomplete")
        matches = set()
        exact = set()
        for i in range(n):
            _, ip, raw_port, _, _, pid = struct.unpack_from("<I4s4sIII", buf, 4 + i * 24)
            # Include wildcard listeners in the observation; tcp4 on all
            # interfaces also answers 127.0.0.1. A mixed table is ambiguous.
            if ip in (b"\x7f\x00\x00\x01", b"\x00" * 4) and int.from_bytes(raw_port[:2], "big") == port:
                matches.add(pid)
                if ip == b"\x7f\x00\x00\x01":
                    exact.add(pid)
        if not matches:
            return OwnerStatus("not_listening", "tcp_listener_absent")
        if len(matches) != 1 or 0 in matches:
            return OwnerStatus("unknown", "tcp_listener_ambiguous")
        if not exact:
            return OwnerStatus("unknown", "tcp_listener_not_loopback_bound")
        return exact.pop()
    return OwnerStatus("unknown", "tcp_table_growing", 122)


class _JobAccounting(ctypes.Structure):
    _fields_ = [
        ("total_user", ctypes.c_int64), ("total_kernel", ctypes.c_int64),
        ("period_user", ctypes.c_int64), ("period_kernel", ctypes.c_int64),
        ("page_faults", w.DWORD), ("total_processes", w.DWORD),
        ("active_processes", w.DWORD), ("terminated_processes", w.DWORD),
    ]


def _query_owner(handle: int, port: int) -> OwnerStatus:
    if not handle:
        return OwnerStatus("unknown", "job_handle_missing")
    try:
        pid = _listener_pid(port)
        if isinstance(pid, OwnerStatus):
            return pid
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = w.HANDLE
        kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        kernel.IsProcessInJob.restype = w.BOOL
        kernel.IsProcessInJob.argtypes = [w.HANDLE, w.HANDLE, ctypes.POINTER(w.BOOL)]
        kernel.CloseHandle.argtypes = [w.HANDLE]
        kernel.CloseHandle.restype = w.BOOL
        process = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not process:
            return OwnerStatus("unknown", "open_listener_process_failed", ctypes.get_last_error())
        try:
            result = w.BOOL()
            if not kernel.IsProcessInJob(process, handle, ctypes.byref(result)):
                return OwnerStatus("unknown", "job_membership_query_failed", ctypes.get_last_error())
            return OwnerStatus("owned", "job_member") if result.value else OwnerStatus("foreign", "not_job_member")
        finally:
            kernel.CloseHandle(process)
    except OSError as error:
        return OwnerStatus("unknown", "windows_query_unavailable", getattr(error, "winerror", None))


def lifecycle(event: str, job, **fields) -> None:
    # Callers pass only fixed event/reason codes and numeric runtime facts.
    _log.info("local_model_lifecycle event=%s pid=%s %s", event,
              getattr(getattr(job, "process", None), "pid", None),
              " ".join(f"{key}={value}" for key, value in fields.items()))


class ModelJob:
    def __init__(self, cmd: list[str], cwd, env: dict[str, str]):
        self.diagnostic_secrets = tuple(value for name, value in env.items() if value and any(part in name.upper() for part in ("KEY", "TOKEN", "SECRET", "PASSWORD")))
        self.process = spawn_in_job(cmd, cwd=cwd, env=env, creationflags=CREATE_NO_WINDOW, pipes=True)
        self.process.stdin.close()
        self._owner_status = None
        self.stdout = bytearray()
        self.stderr = bytearray()
        self.readers = [Thread(target=self._read, args=(s, keep), daemon=True)
                        for s, keep in ((self.process.stdout, True), (self.process.stderr, False))]
        for t in self.readers:
            t.start()

    def _read(self, stream, keep: bool):
        try:
            read = getattr(stream, "read1", stream.read)
            while chunk := read(64 * 1024):
                if keep:
                    self.stdout.extend(chunk)
                    del self.stdout[:-512 * 1024]
                else:
                    self.stderr.extend(chunk)
                    del self.stderr[:-8192]
        except (OSError, ValueError):
            pass

    def owner_status(self, port: int) -> OwnerStatus:
        result = _query_owner(self.process.job_handle, port)
        if result != self._owner_status:
            self._owner_status = result
            lifecycle("owner", self, port=port, state=result.state, reason=result.reason, winerror=result.winerror)
        return result

    def owns(self, port: int) -> bool:
        return self.owner_status(port).state == "owned"

    def active_processes(self) -> int | None:
        # Some launchers exit successfully before their server children do.
        # Failed accounting is not proof the application has ended.
        if not self.process.job_handle:
            return None
        try:
            query = ctypes.WinDLL("kernel32", use_last_error=True).QueryInformationJobObject
            query.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD)]
            query.restype = w.BOOL
            state = _JobAccounting()
            if query(self.process.job_handle, 1, ctypes.byref(state), ctypes.sizeof(state), None):
                return state.active_processes
        except OSError:
            pass
        return None

    def close(self) -> None:
        if self.process.job_handle:
            self.process.terminate_tree()
            self.process.release_job()
            for t in self.readers:
                t.join(timeout=1)
            self.process.close()
